"""Login flow with optional OTP pause for Telegram user input."""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from .config import get_settings
from .logger import setup_logger
from .models import SessionState
from .session_manager import SessionManager

log = setup_logger("login")

OtpCallback = Callable[[str], Awaitable[str | None]]
# callback(prompt) -> otp code or None


class LoginManager:
    def __init__(self, session: SessionManager | None = None) -> None:
        self.settings = get_settings()
        self.session = session or SessionManager()
        self._otp_event: asyncio.Event | None = None
        self._otp_value: str | None = None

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
                if await loc.is_visible(timeout=1500):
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
                if await loc.is_visible(timeout=1500):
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
            "2fa",
            "two-factor",
            "authenticate your",
            "passcode",
        ]
        blob = f"{url} {text}".lower()
        return any(n in blob for n in needles)

    async def login(
        self,
        page,
        url: str,
        email: str | None = None,
        password: str | None = None,
        otp_provider: OtpCallback | None = None,
    ) -> SessionState:
        email = email or self.settings.site_email
        password = password or self.settings.site_password
        if not email or not password:
            log.error("missing email/password for login")
            self.session.mark(SessionState.INVALID, reason="missing_credentials")
            return SessionState.INVALID

        log.info("navigating login url=%s", url)
        await page.goto(url, wait_until="domcontentloaded")
        await page.wait_for_timeout(1000)

        email_selectors = [
            'input[type="email"]',
            'input[name="email"]',
            'input[name="username"]',
            'input[autocomplete="username"]',
            'input[placeholder*="email" i]',
            'input[id*="email" i]',
        ]
        pass_selectors = [
            'input[type="password"]',
            'input[name="password"]',
            'input[autocomplete="current-password"]',
            'input[id*="password" i]',
        ]
        submit_selectors = [
            'button[type="submit"]',
            'input[type="submit"]',
            'button:has-text("Log in")',
            'button:has-text("Login")',
            'button:has-text("Sign in")',
            'button:has-text("Continue")',
            '[data-testid*="login" i]',
        ]

        ok_email = await self._fill_first(page, email_selectors, email)
        ok_pass = await self._fill_first(page, pass_selectors, password)
        if not (ok_email and ok_pass):
            log.warning("could not find email/password fields")
            self.session.mark(SessionState.INVALID, reason="fields_not_found")
            return SessionState.INVALID

        await self._click_first(page, submit_selectors)
        await page.wait_for_timeout(2500)

        body = ""
        try:
            body = await page.inner_text("body")
        except Exception:
            body = ""
        url_now = page.url or ""

        if self._detect_otp(body, url_now):
            self.session.mark(SessionState.OTP_REQUIRED, url=url_now)
            log.info("OTP required — waiting for user")
            code = None
            if otp_provider:
                code = await otp_provider(
                    "Login butuh OTP/2FA. Kirim kode dengan perintah:\n`/otp 123456`"
                )
            if not code:
                code = await self.wait_otp(timeout=300)
            if not code:
                log.error("OTP timeout")
                return SessionState.OTP_REQUIRED

            otp_selectors = [
                'input[name*="otp" i]',
                'input[id*="otp" i]',
                'input[autocomplete="one-time-code"]',
                'input[inputmode="numeric"]',
                'input[type="tel"]',
                'input[name*="code" i]',
                'input[placeholder*="code" i]',
            ]
            if not await self._fill_first(page, otp_selectors, code):
                # try typing into focused field
                await page.keyboard.type(code)
            await self._click_first(
                page,
                submit_selectors
                + [
                    'button:has-text("Verify")',
                    'button:has-text("Confirm")',
                    'button:has-text("Submit")',
                ],
            )
            await page.wait_for_timeout(2500)

        state = await self.session.validate(page)
        if state == SessionState.VALID:
            log.info("login success")
        else:
            # if still not clearly invalid and we left login page, accept as valid
            if "/login" not in (page.url or "").lower():
                self.session.mark(SessionState.VALID, url=page.url)
                state = SessionState.VALID
                log.info("login assumed success (left login page)")
        return state
