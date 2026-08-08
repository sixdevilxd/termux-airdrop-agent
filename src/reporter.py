"""Live action reports to Telegram + Termux console."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Awaitable, Callable

from .logger import setup_logger

log = setup_logger("report")

NotifyFn = Callable[[str, str | None], Awaitable[None]]


def _ts() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%H:%M:%S")


class ActionReporter:
    """Every agent action is printed on Termux and pushed to Telegram."""

    def __init__(self, notify: NotifyFn | None = None) -> None:
        self.notify = notify
        self._step = 0

    def set_notify(self, notify: NotifyFn | None) -> None:
        self.notify = notify

    def termux(self, message: str) -> None:
        line = f"[{_ts()}] {message}"
        print(line, flush=True)
        log.info(message)

    async def action(
        self,
        title: str,
        detail: str = "",
        photo: str | None = None,
        level: str = "info",
    ) -> None:
        self._step += 1
        icon = {
            "info": "ℹ️",
            "ok": "✅",
            "warn": "⚠️",
            "err": "❌",
            "wait": "⏳",
            "run": "▶️",
            "scan": "🔎",
            "login": "🔐",
            "brain": "🧠",
            "done": "🏁",
        }.get(level, "•")
        msg = f"{icon} *[{self._step}]* {title}"
        if detail:
            msg += f"\n{detail}"
        self.termux(f"{icon} [{self._step}] {title}" + (f" — {detail}" if detail else ""))
        if self.notify:
            try:
                await self.notify(msg, photo)
            except Exception as exc:
                self.termux(f"notify failed: {exc}")
                print(f"notify failed: {exc}", file=sys.stderr, flush=True)

    async def phase(self, name: str, detail: str = "") -> None:
        await self.action(f"PHASE: {name}", detail, level="run")
