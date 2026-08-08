"""Classify tasks into AUTO / MANUAL / UNSUPPORTED."""

from __future__ import annotations

import re
from typing import Iterable

from .config import load_yaml_config
from .logger import setup_logger
from .models import Task, TaskKind

log = setup_logger("classifier")


class TaskClassifier:
    def __init__(self) -> None:
        cfg = load_yaml_config().get("classifier", {})
        self.auto_patterns = [re.compile(p, re.I) for p in cfg.get("auto_patterns", [])]
        self.manual_patterns = [re.compile(p, re.I) for p in cfg.get("manual_patterns", [])]
        self.unsupported_patterns = [
            re.compile(p, re.I) for p in cfg.get("unsupported_patterns", [])
        ]

    def _blob(self, task: Task) -> str:
        parts = [task.title, task.description, task.url]
        parts.extend(str(v) for v in task.metadata.values())
        return "\n".join(parts)

    def _match_any(self, text: str, patterns: Iterable[re.Pattern]) -> str | None:
        for p in patterns:
            if p.search(text):
                return p.pattern
        return None

    def classify(self, task: Task) -> Task:
        text = self._blob(task)
        if hit := self._match_any(text, self.unsupported_patterns):
            task.kind = TaskKind.UNSUPPORTED
            task.metadata["classify_reason"] = f"unsupported:{hit}"
        elif hit := self._match_any(text, self.manual_patterns):
            task.kind = TaskKind.MANUAL
            task.metadata["classify_reason"] = f"manual:{hit}"
        elif hit := self._match_any(text, self.auto_patterns):
            task.kind = TaskKind.AUTO
            task.metadata["classify_reason"] = f"auto:{hit}"
        else:
            # default conservative: manual if unknown long form, else auto-ish simple
            if len(text) > 280 or "wallet" in text.lower():
                task.kind = TaskKind.MANUAL
                task.metadata["classify_reason"] = "default:manual"
            else:
                task.kind = TaskKind.AUTO
                task.metadata["classify_reason"] = "default:auto"
        log.info("classified %s -> %s (%s)", task.id, task.kind.value, task.metadata.get("classify_reason"))
        return task
