"""Playwright browser lifecycle for Termux."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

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

    def _user_data_dir(self) -> Path:
        p = Path(self.settings.user_data_dir)
        return p if p.is_absolute() else ROOT / p

    def _proxy(self) -> dict | None:
        proxy = self.settings.https_proxy or self.settings.http_proxy
        if not proxy:
            return None
        return {"server": proxy}

    async def start(self) -> Page:
        if self.page:
            return self.page

        cfg = self.yaml.get("browser", {})
        viewport = cfg.get("viewport", {"width": 390, "height": 844})
        self._pw = await async_playwright().start()

        launch_args = {
            "headless": self.settings.headless,
            "args": [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ],
        }
        proxy = self._proxy()
        if proxy:
            launch_args["proxy"] = proxy

        # persistent context keeps cookies between runs (good for Termux)
        user_data = str(self._user_data_dir())
        storage = self.session.storage_state_path

        try:
            self.context = await self._pw.chromium.launch_persistent_context(
                user_data_dir=user_data,
                headless=self.settings.headless,
                viewport=viewport,
                args=launch_args["args"],
                proxy=proxy,
                locale="en-US",
                timezone_id="Asia/Jakarta",
            )
            self.browser = self.context.browser
        except Exception as exc:
            log.warning("persistent context failed (%s), fallback launch", exc)
            self.browser = await self._pw.chromium.launch(**launch_args)
            ctx_kwargs: dict = {
                "viewport": viewport,
                "locale": "en-US",
                "timezone_id": "Asia/Jakarta",
            }
            if storage:
                ctx_kwargs["storage_state"] = str(storage)
            self.context = await self.browser.new_context(**ctx_kwargs)

        self.context.set_default_timeout(cfg.get("default_timeout_ms", 30000))
        self.context.set_default_navigation_timeout(
            cfg.get("navigation_timeout_ms", 45000)
        )
        self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        log.info("browser started headless=%s", self.settings.headless)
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
async def browser_page(session: SessionManager | None = None) -> AsyncIterator[tuple[BrowserService, Page]]:
    svc = BrowserService(session=session)
    page = await svc.start()
    try:
        yield svc, page
    finally:
        await svc.stop()
