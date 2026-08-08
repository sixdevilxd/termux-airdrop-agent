"""Browser session validity + secure storage helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import ROOT, get_settings
from .logger import setup_logger
from .models import SessionState

log = setup_logger("session")


class SessionManager:
    """Tracks login cookies/storage state on disk."""

    def __init__(self) -> None:
        s = get_settings()
        self.session_dir = Path(s.session_dir)
        if not self.session_dir.is_absolute():
            self.session_dir = ROOT / self.session_dir
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.session_dir / "storage_state.json"
        self.meta_path = self.session_dir / "session_meta.json"
        self._state = SessionState.UNKNOWN

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def storage_state_path(self) -> Path | None:
        return self.state_path if self.state_path.exists() else None

    def load_meta(self) -> dict[str, Any]:
        if not self.meta_path.exists():
            return {}
        try:
            return json.loads(self.meta_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def save_meta(self, meta: dict[str, Any]) -> None:
        self.meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    def mark(self, state: SessionState, **extra: Any) -> None:
        self._state = state
        meta = self.load_meta()
        meta.update({"state": state.value, **extra})
        self.save_meta(meta)
        log.info("session state -> %s", state.value)

    def has_saved_session(self) -> bool:
        return self.state_path.exists() and self.state_path.stat().st_size > 10

    async def validate(self, page) -> SessionState:
        """Heuristic session check on current page."""
        try:
            url = (page.url or "").lower()
            content = (await page.content()).lower()
            logout_signals = [
                "sign in",
                "log in",
                "login",
                "email address",
                "password",
                "/login",
                "authenticate",
            ]
            logged_in_signals = [
                "log out",
                "logout",
                "sign out",
                "my account",
                "dashboard",
                "profile",
                "quest",
                "task list",
            ]
            if any(s in url for s in ("/login", "/signin", "/auth")):
                self.mark(SessionState.INVALID, url=page.url)
                return SessionState.INVALID

            text = content[:20000]
            has_login = sum(1 for s in logout_signals if s in text)
            has_app = sum(1 for s in logged_in_signals if s in text)

            if has_login >= 2 and has_app == 0:
                self.mark(SessionState.INVALID, url=page.url)
                return SessionState.INVALID
            if has_app >= 1:
                self.mark(SessionState.VALID, url=page.url)
                return SessionState.VALID

            # fallback: cookies present
            if self.has_saved_session():
                self.mark(SessionState.VALID, url=page.url, weak=True)
                return SessionState.VALID
            self.mark(SessionState.UNKNOWN, url=page.url)
            return SessionState.UNKNOWN
        except Exception as exc:
            log.warning("validate failed: %s", exc)
            self.mark(SessionState.UNKNOWN, error=str(exc))
            return SessionState.UNKNOWN

    async def save_storage_state(self, context) -> Path:
        path = self.state_path
        await context.storage_state(path=str(path))
        self.mark(SessionState.VALID, saved=True)
        log.info("saved storage state -> %s", path)
        return path

    def clear(self) -> None:
        for p in (self.state_path, self.meta_path):
            if p.exists():
                p.unlink()
        self._state = SessionState.LOGGED_OUT
        log.info("session cleared")
