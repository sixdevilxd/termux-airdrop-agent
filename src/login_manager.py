"""Login flow: open site → Gmail/email+password → OTP pause → save session."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Awaitable, Callable

from .config import get_settings
from .logger import setup_logger
from .models import SessionState
from .session_manager import SessionManager

if TYPE_CHECKING:
    from .reporter import ActionReporter

log = setup_logger("login")

OtpCallback = Callable[[str], Awaitable[str | None]]


class LoginManager:
    def __init__(
        self,
        session: SessionManager | None = None,
        reporter: "ActionReporter | None" = None,
    ) -> None:
        self.settings = get_settings()
        self.session = session or SessionManager()
        self.reporter = reporter
        self._otp_event: asyncio.Event | None = None
        self._otp_value: str | None = None

    def set_reporter(self, reporter: "ActionReporter | None") -> None:
        self.reporter = reporter

    async def _report(self, title: str, detail: str = "", level: str = "login") -> None:
        if self.reporter:
            await self.reporter.action(title, detail, level=level)
        else:
            log.info("%s %s", title, detail)

    def submit_otp(self, code: str) -> None:
        self._otp_value = code.strip()
        if self._otp_event:
            self._otp_event.set()

    async def wait_otp(self, timeout: float = 300.0) -> str | None:
        self._otp_event = asyncio.Event()
        self._otp_value = None
        try:
            await asyncio.wait_for(self._otp_event.wait(), timeout=timeout)
            return self._otp_value
        except asyncio.TimeoutError:
            return None
        finally:
            self._otp_event = None

    async def _fill_first(self, page, selectors: list[str], value: str) -> bool:
        for sel in selectors:
            loc = page.locator(sel).first
            try:
                if await loc.count() == 0:
                    continue
                if await loc.is_visible(timeout=2000):
                    await loc.click(timeout=2000)
                    await loc.fill("")
                    await loc.fill(value)
                    return True
            except Exception:
                continue
        return False

    async def _click_first(self, page, selectors: list[str]) -> bool:
        for sel in selectors:
            loc = page.locator(sel).first
            try:
                if await loc.count() == 0:
                    continue
                if await loc.is_visible(timeout=2000):
                    await loc.click()
                    return True
            except Exception:
                continue
        return False

    def _detect_otp(self, text: str, url: str) -> bool:
        needles = [
            "otp",
            "one-time",
            "verification code",
            "enter code",
            "enter the code",
            "2fa",
            "two-factor",
            "two step",
            "2-step",
            "authenticate your",
            "passcode",
            "security code",
            "verify it's you",
            "verify its you",
            "confirm it's you",
            "gmail code",
            "sent a code",
            "we sent",
            "check your email",
            "verification email",
        ]
        blob = f"{url} {text}".lower()
        return any(n in blob for n in needles)

    def _looks_like_password_page(self, text: str, url: str) -> bool:
        blob = f"{url} {text}".lower()
        return any(
            x in blob
            for x in (
                "enter your password",
                "type your password",
                "password",
                "show password",
            )
        ) and "input" not in blob[:20]

    async def _try_google_button(self, page) -> bool:
        selectors = [
            'button:has-text("Google")',
            'a:has-text("Google")',
            'button:has-text("Continue with Google")',
            'a:has-text("Continue with Google")',
            'button:has-text("Sign in with Google")',
            'a:has-text("Sign in with Google")',
            'button:has-text("Login with Google")',
            'a:has-text("Login with Google")',
            'button:has-text("Gmail")',
            '[aria-label*="Google" i]',
            'div[role="button"]:has-text("Google")',
            'img[alt*="Google" i]',
        ]
        return await self._click_first(page, selectors)

    async def _fill_email_then_continue(self, page, email: str) -> bool:
        email_selectors = [
            'input[type="email"]',
            'input[name="email"]',
            'input[name="identifier"]',
            'input[name="username"]',
            'input[autocomplete="username"]',
            'input[autocomplete="email"]',
            'input[placeholder*="email" i]',
            'input[placeholder*="gmail" i]',
            'input[id*="email" i]',
            'input[id*="identifier" i]',
            '#identifierId',
        ]
        ok = await self._fill_first(page, email_selectors, email)
        if not ok:
            return False
        await self._report("Isi email/Gmail", email, level="login")
        await self._click_first(
            page,
            [
                'button[type="submit"]',
                'input[type="submit"]',
                'button:has-text("Next")',
                'button:has-text("Continue")',
                'button:has-text("Lanjut")',
                'button:has-text("Berikutnya")',
                '#identifierNext',
                'div[role="button"]:has-text("Next")',
            ],
        )
        await page.wait_for_timeout(2000)
        return True

    async def _fill_password_then_submit(self, page, password: str) -> bool:
        pass_selectors = [
            'input[type="password"]',
            'input[name="password"]',
            'input[name="Passwd"]',
            'input[autocomplete="current-password"]',
            'input[id*="password" i]',
            'input[name="pass"]',
        ]
        ok = await self._fill_first(page, pass_selectors, password)
        if not ok:
            return False
        await self._report("Isi password", "••••••••", level="login")
        await self._click_first(
            page,
            [
                'button[type="submit"]',
                'input[type="submit"]',
                'button:has-text("Next")',
                'button:has-text("Log in")',
                'button:has-text("Login")',
                'button:has-text("Sign in")',
                'button:has-text("Continue")',
                'button:has-text("Masuk")',
                '#passwordNext',
                'div[role="button"]:has-text("Next")',
            ],
        )
        await page.wait_for_timeout(2500)
        return True

    async def _handle_otp(self, page, otp_provider: OtpCallback | None) -> bool:
        body = ""
        try:
            body = await page.inner_text("body")
        except Exception:
            body = ""
        url_now = page.url or ""
        if not self._detect_otp(body, url_now):
            return False

        self.session.mark(SessionState.OTP_REQUIRED, url=url_now)
        await self._report(
            "OTP / 2FA dibutuhkan",
            "Kirim kode di Telegram: `/otp 123456` (atau balas angka saja)",
            level="wait",
        )
        code = None
        if otp_provider:
            code = await otp_provider(
                "🔐 *OTP dibutuhkan*\n"
                "Agent sudah isi Gmail+password.\n"
                "Kirim kode verifikasi:\n`/otp 123456`\n"
                "atau balas angka OTP saja."
            )
        if not code:
            code = await self.wait_otp(timeout=300)
        if not code:
            await self._report("OTP timeout", "User tidak kirim kode dalam 5 menit", level="err")
            return False

        await self._report("OTP diterima", "Mengisi kode verifikasi…", level="login")
        otp_selectors = [
            'input[name*="otp" i]',
            'input[id*="otp" i]',
            'input[autocomplete="one-time-code"]',
            'input[inputmode="numeric"]',
            'input[type="tel"]',
            'input[name*="code" i]',
            'input[id*="code" i]',
            'input[placeholder*="code" i]',
            'input[aria-label*="code" i]',
            'input[type="text"]',
        ]
        if not await self._fill_first(page, otp_selectors, code):
            await page.keyboard.type(code)
        await self._click_first(
            page,
            [
                'button[type="submit"]',
                'button:has-text("Verify")',
                'button:has-text("Confirm")',
                'button:has-text("Submit")',
                'button:has-text("Continue")',
                'button:has-text("Next")',
                'button:has-text("Verifikasi")',
            ],
        )
        await page.wait_for_timeout(2500)
        return True

    async def login(
        self,
        page,
        url: str,
        email: str | None = None,
        password: str | None = None,
        otp_provider: OtpCallback | None = None,
    ) -> SessionState:
        email = (email or self.settings.site_email or "").strip()
        password = (password or self.settings.site_password or "").strip()
        if not email or not password:
            await self._report(
                "Login gagal",
                "Gmail/email & password kosong. Isi SITE_EMAIL & SITE_PASSWORD di .env atau /login email|pass|url",
                level="err",
            )
            self.session.mark(SessionState.INVALID, reason="missing_credentials")
            return SessionState.INVALID

        await self._report("Buka website", url, level="run")
        await page.goto(url, wait_until="domcontentloaded")
        await page.wait_for_timeout(1200)

        # Prefer Google / Gmail SSO if present
        clicked_google = await self._try_google_button(page)
        if clicked_google:
            await self._report("Klik Continue with Google / Gmail", page.url or "", level="login")
            await page.wait_for_timeout(2000)

        # Step 1: email (Google often splits email then password)
        filled_email = await self._fill_email_then_continue(page, email)
        if not filled_email:
            # maybe email+password same page
            await self._report(
                "Field email tidak ketemu di langkah 1",
                "Coba isi email+password satu halaman",
                level="warn",
            )

        # Step 2: password page
        body = ""
        try:
            body = await page.inner_text("body")
        except Exception:
            pass
        filled_pass = await self._fill_password_then_submit(page, password)
        if not filled_pass and filled_email:
            # wait a bit more for password form
            await page.wait_for_timeout(1500)
            filled_pass = await self._fill_password_then_submit(page, password)

        if not filled_email and not filled_pass:
            await self._report(
                "Form login tidak ditemukan",
                "Halaman mungkin beda layout — screenshot & manual /login ulang",
                level="err",
            )
            self.session.mark(SessionState.INVALID, reason="fields_not_found")
            return SessionState.INVALID

        # If only email filled and password still visible
        if filled_email and not filled_pass:
            try:
                body = await page.inner_text("body")
            except Exception:
                body = ""
            if self._looks_like_password_page(body, page.url or ""):
                filled_pass = await self._fill_password_then_submit(page, password)

        # OTP / 2FA
        await self._handle_otp(page, otp_provider)
        # sometimes OTP appears after extra wait
        await page.wait_for_timeout(1500)
        await self._handle_otp(page, otp_provider)

        state = await self.session.validate(page)
        if state == SessionState.VALID:
            await self._report("Login sukses", page.url or "", level="ok")
        else:
            if "/login" not in (page.url or "").lower() and "signin" not in (page.url or "").lower():
                self.session.mark(SessionState.VALID, url=page.url)
                state = SessionState.VALID
                await self._report("Login diasumsikan sukses (keluar halaman login)", page.url or "", level="ok")
            else:
                await self._report("Login belum valid", page.url or "", level="warn")
        return state
