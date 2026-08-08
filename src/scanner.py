"""Scan pages / configs for available tasks."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

from .logger import setup_logger
from .models import Task

log = setup_logger("scanner")


class TaskScanner:
    """Extract candidate tasks from a quest/task board page."""

    BUTTON_TEXT_RE = re.compile(
        r"\b(claim|check[- ]?in|verify|complete|start|join|follow|like|visit|daily|quest|task)\b",
        re.I,
    )

    async def scan_page(self, page, source_url: str = "") -> list[Task]:
        tasks: list[Task] = []
        base = source_url or page.url or ""

        # 1) structured cards with data attributes
        cards = page.locator(
            "[data-task], [data-quest], .task-card, .quest-card, .mission-card, li.task, div.task"
        )
        count = 0
        try:
            count = await cards.count()
        except Exception:
            count = 0

        for i in range(min(count, 40)):
            card = cards.nth(i)
            try:
                text = (await card.inner_text(timeout=1500)).strip()
            except Exception:
                continue
            if not text or len(text) < 3:
                continue
            title = text.splitlines()[0][:120]
            href = None
            try:
                link = card.locator("a[href]").first
                if await link.count():
                    href = await link.get_attribute("href")
            except Exception:
                href = None
            url = urljoin(base, href) if href else base
            tasks.append(
                Task(
                    title=title,
                    description=text[:1000],
                    url=url,
                    source="page_card",
                    metadata={"index": i},
                )
            )

        # 2) actionable buttons/links if few cards found
        if len(tasks) < 3:
            loc = page.locator("button, a, [role='button']")
            try:
                n = await loc.count()
            except Exception:
                n = 0
            seen: set[str] = set()
            for i in range(min(n, 80)):
                el = loc.nth(i)
                try:
                    text = (await el.inner_text(timeout=800)).strip()
                except Exception:
                    continue
                if not text or not self.BUTTON_TEXT_RE.search(text):
                    continue
                key = text.lower()[:80]
                if key in seen:
                    continue
                seen.add(key)
                href = None
                try:
                    href = await el.get_attribute("href")
                except Exception:
                    pass
                tasks.append(
                    Task(
                        title=text[:120],
                        description=f"Action element: {text[:200]}",
                        url=urljoin(base, href) if href else base,
                        source="page_action",
                        metadata={"button_text": text[:200]},
                    )
                )

        # 3) dedupe by title
        uniq: dict[str, Task] = {}
        for t in tasks:
            k = t.title.strip().lower()
            if k and k not in uniq:
                uniq[k] = t
        out = list(uniq.values())
        log.info("scan found %d tasks on %s", len(out), base)
        return out

    def from_manual_list(self, items: list[dict[str, Any]], source: str = "manual") -> list[Task]:
        tasks: list[Task] = []
        for item in items:
            tasks.append(
                Task(
                    title=str(item.get("title") or item.get("name") or "untitled"),
                    description=str(item.get("description") or ""),
                    url=str(item.get("url") or ""),
                    source=source,
                    metadata={k: v for k, v in item.items() if k not in {"title", "name", "description", "url"}},
                )
            )
        return tasks
