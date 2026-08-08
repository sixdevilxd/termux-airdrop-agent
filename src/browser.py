"""Playwright browser lifecycle — prefers system Chromium (Termux/Debian)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from .browser_detect import chromium_launch_args, detect_chromium
from .config import ROOT, get_settings, load_yaml_config
from .logger import setup_logger
from .session_manager import SessionManager

log = setup_logger("browser")


class BrowserService:
    def __init__(self, session: SessionManager | None = None) -> None:
        self.settings = get_settings()
        self.yaml = load_yaml_config()
        self.session = session or SessionManager()
        self._pw = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.executable_path: str | None = None

    def _user_data_dir(self) -> Path:
        p = Path(self.settings.user_data_dir)
        return p if p.is_absolute() else ROOT / p

    def _proxy(self) -> dict | None:
        proxy = self.settings.https_proxy or self.settings.http_proxy
        if not proxy:
            return None
        return {"server": proxy}

    def resolve_executable(self) -> str | None:
        explicit = (
            getattr(self.settings, "chromium_path", "")
            or getattr(self.settings, "browser_executable_path", "")
            or ""
        )
        path = detect_chromium(explicit or None)
        self.executable_path = path
        if path:
            log.info("using system chromium: %s", path)
        else:
            log.warning(
                "system chromium NOT found — Playwright will try bundled browser "
                "(often fails on Termux). Set CHROMIUM_PATH in .env"
            )
        return path

    async def start(self) -> Page:
        if self.page:
            return self.page

        cfg = self.yaml.get("browser", {})
        viewport = cfg.get("viewport", {"width": 390, "height": 844})
        self._pw = await async_playwright().start()

        exe = self.resolve_executable()
        args = chromium_launch_args()
        # optional extra args from env (space-separated)
        extra = (getattr(self.settings, "browser_args", "") or "").strip()
        if extra:
            args.extend(extra.split())

        proxy = self._proxy()
        user_data = str(self._user_data_dir())
        storage = self.session.storage_state_path

        launch_common: dict = {
            "headless": self.settings.headless,
            "args": args,
        }
        if exe:
            launch_common["executable_path"] = exe
        if proxy:
            launch_common["proxy"] = proxy

        # 1) persistent context (keeps login cookies on disk)
        try:
            self.context = await self._pw.chromium.launch_persistent_context(
                user_data_dir=user_data,
                viewport=viewport,
                locale="en-US",
                timezone_id="Asia/Jakarta",
                **launch_common,
            )
            self.browser = self.context.browser
            log.info(
                "browser started (persistent) headless=%s exe=%s",
                self.settings.headless,
                exe or "bundled",
            )
        except Exception as exc:
            log.warning("persistent context failed (%s), fallback launch", exc)
            # 2) plain launch + new context
            try:
                self.browser = await self._pw.chromium.launch(**launch_common)
            except Exception as exc2:
                log.error("chromium launch failed: %s", exc2)
                # 3) last try: channel chrome if set
                channel = (self.settings.browser_channel or "").strip()
                if channel and channel not in ("chromium",):
                    log.info("retry with channel=%s", channel)
                    launch_common.pop("executable_path", None)
                    launch_common["channel"] = channel
                    self.browser = await self._pw.chromium.launch(**launch_common)
                else:
                    raise RuntimeError(
                        "Gagal start Chromium.\n"
                        f"Last error: {exc2}\n"
                        "Cek: which chromium | which chromium-browser\n"
                        "Atau set CHROMIUM_PATH=/path/ke/chromium di .env\n"
                        "Kalau Chromium di Debian proot, isi path rootfs-nya "
                        "(lihat scripts/detect_chromium.sh)."
                    ) from exc2

            ctx_kwargs: dict = {
                "viewport": viewport,
                "locale": "en-US",
                "timezone_id": "Asia/Jakarta",
            }
            if storage:
                ctx_kwargs["storage_state"] = str(storage)
            self.context = await self.browser.new_context(**ctx_kwargs)
            log.info(
                "browser started (fallback) headless=%s exe=%s",
                self.settings.headless,
                exe or "bundled/channel",
            )

        self.context.set_default_timeout(cfg.get("default_timeout_ms", 30000))
        self.context.set_default_navigation_timeout(
            cfg.get("navigation_timeout_ms", 45000)
        )
        self.page = (
            self.context.pages[0] if self.context.pages else await self.context.new_page()
        )
        return self.page

    async def screenshot(self, name: str = "shot") -> str:
        assert self.page
        out_dir = Path(self.settings.screenshot_dir)
        if not out_dir.is_absolute():
            out_dir = ROOT / out_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{name}.png"
        await self.page.screenshot(path=str(path), full_page=True)
        return str(path)

    async def save_session(self) -> None:
        if self.context:
            await self.session.save_storage_state(self.context)

    async def stop(self) -> None:
        try:
            if self.context:
                await self.save_session()
                await self.context.close()
            elif self.browser:
                await self.browser.close()
        finally:
            if self._pw:
                await self._pw.stop()
            self.page = None
            self.context = None
            self.browser = None
            self._pw = None
            log.info("browser stopped")


@asynccontextmanager
async def browser_page(
    session: SessionManager | None = None,
) -> AsyncIterator[tuple[BrowserService, Page]]:
    svc = BrowserService(session=session)
    page = await svc.start()
    try:
        yield svc, page
    finally:
        await svc.stop()
