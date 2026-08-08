"""Status aggregation + notify hooks."""

from __future__ import annotations

from typing import TYPE_CHECKING, Awaitable, Callable

from .db import TaskDB
from .logger import setup_logger
from .models import AgentStatus, SessionState, Task, TaskStatus, utcnow

if TYPE_CHECKING:
    from .reporter import ActionReporter

log = setup_logger("status")

NotifyFn = Callable[[str, str | None], Awaitable[None]]


class StatusManager:
    def __init__(
        self,
        db: TaskDB,
        notify: NotifyFn | None = None,
        reporter: "ActionReporter | None" = None,
    ) -> None:
        self.db = db
        self.notify = notify
        self.reporter = reporter
        self.status = AgentStatus()

    def set_session(self, state: SessionState) -> None:
        self.status.session = state

    def set_running(self, running: bool, message: str = "") -> None:
        self.status.running = running
        if message:
            self.status.message = message

    def set_current_task(self, task_id: str | None) -> None:
        self.status.current_task_id = task_id

    async def refresh_counts(self) -> AgentStatus:
        counts = await self.db.counts()
        self.status.pending_count = counts.get("pending", 0) + counts.get("queued", 0)
        self.status.success_count = counts.get("success", 0)
        self.status.failed_count = counts.get("failed", 0) + counts.get("manual_required", 0)
        return self.status

    async def on_task_result(self, task: Task) -> None:
        await self.refresh_counts()
        emoji = {
            TaskStatus.SUCCESS: "✅",
            TaskStatus.FAILED: "❌",
            TaskStatus.MANUAL_REQUIRED: "🖐️",
            TaskStatus.WAITING_USER: "⏳",
            TaskStatus.SKIPPED: "⏭️",
            TaskStatus.QUEUED: "🔁",
        }.get(task.status, "ℹ️")
        msg = (
            f"{emoji} *{task.status.value}*\n"
            f"Task: `{task.title}`\n"
            f"ID: `{task.id}`\n"
            f"Note: {task.result_note or '-'}"
        )
        log.info("task result %s %s", task.id, task.status.value)
        if self.reporter:
            level = "ok" if task.status == TaskStatus.SUCCESS else "err"
            if task.status in (TaskStatus.MANUAL_REQUIRED, TaskStatus.WAITING_USER):
                level = "wait"
            if task.status == TaskStatus.SKIPPED:
                level = "warn"
            await self.reporter.action(
                f"Result `{task.id}` → {task.status.value}",
                f"{task.title}\n{task.result_note or '-'}",
                photo=task.screenshot_path,
                level=level,
            )
        elif self.notify:
            await self.notify(msg, task.screenshot_path)

    async def broadcast(self, message: str, photo: str | None = None) -> None:
        log.info(message)
        if self.reporter:
            await self.reporter.action(message, photo=photo, level="info")
        elif self.notify:
            await self.notify(message, photo)

    def summary_text(self) -> str:
        s = self.status
        return (
            "📊 *Agent Status*\n"
            f"Running: `{s.running}`\n"
            f"Session: `{s.session.value}`\n"
            f"Current: `{s.current_task_id or '-'}`\n"
            f"Pending: `{s.pending_count}` | OK: `{s.success_count}` | Fail/Manual: `{s.failed_count}`\n"
            f"Msg: {s.message}\n"
            f"Last scan: `{s.last_scan_at.isoformat() if s.last_scan_at else '-'}`"
        )

    def mark_scanned(self) -> None:
        self.status.last_scan_at = utcnow()
