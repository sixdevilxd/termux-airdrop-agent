"""Permission / safety gate before execution."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .config import get_settings, load_yaml_config
from .logger import setup_logger
from .models import Task

log = setup_logger("safety")


@dataclass
class SafetyVerdict:
    allowed: bool
    risky: bool = False
    reason: str = ""
    require_confirm: bool = False


class SafetyChecker:
    def __init__(self) -> None:
        self.settings = get_settings()
        cfg = load_yaml_config().get("safety", {})
        self.blocked = [b.lower() for b in cfg.get("blocked_actions", [])]
        self.risky_keywords = [k.lower() for k in cfg.get("risky_keywords", [])]

    def _text(self, task: Task) -> str:
        bits = [task.title, task.description, task.url]
        for step in task.steps:
            bits.append(step.description or "")
            bits.append(step.value or "")
            bits.append(step.selector or "")
        return " ".join(bits).lower()

    def check(self, task: Task) -> SafetyVerdict:
        text = self._text(task)

        for blocked in self.blocked:
            if blocked.replace("_", " ") in text or blocked in text:
                log.warning("blocked task %s reason=%s", task.id, blocked)
                return SafetyVerdict(
                    allowed=False,
                    risky=True,
                    reason=f"blocked_action:{blocked}",
                )

        risky_hit = None
        for kw in self.risky_keywords:
            if re.search(rf"\b{re.escape(kw)}\b", text, re.I):
                risky_hit = kw
                break

        if risky_hit:
            if self.settings.safe_mode and self.settings.require_confirm_risky:
                return SafetyVerdict(
                    allowed=False,
                    risky=True,
                    reason=f"risky_needs_confirm:{risky_hit}",
                    require_confirm=True,
                )
            if self.settings.safe_mode:
                return SafetyVerdict(
                    allowed=False,
                    risky=True,
                    reason=f"safe_mode_block:{risky_hit}",
                )
            return SafetyVerdict(
                allowed=True,
                risky=True,
                reason=f"risky_allowed:{risky_hit}",
                require_confirm=self.settings.require_confirm_risky,
            )

        return SafetyVerdict(allowed=True, reason="ok")
