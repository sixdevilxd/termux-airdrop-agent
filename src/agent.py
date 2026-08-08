"""Core AI Web Task Agent orchestrator."""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from .browser import BrowserService
from .classifier import TaskClassifier
from .config import ensure_data_dirs, get_settings
from .db import TaskDB
from .executor import TaskExecutor
from .llm import LLMClient
from .login_manager import LoginManager
from .logger import setup_logger
from .models import SessionState, Task, TaskKind, TaskStatus
from .planner import TaskPlanner
from .safety import SafetyChecker
from .scanner import TaskScanner
from .session_manager import SessionManager
from .status_manager import StatusManager

log = setup_logger("agent")

OtpProvider = Callable[[str], Awaitable[str | None]]
NotifyFn = Callable[[str, str | None], Awaitable[None]]


class WebTaskAgent:
    def __init__(self, notify: NotifyFn | None = None) -> None:
        ensure_data_dirs()
        self.settings = get_settings()
        self.db = TaskDB()
        self.session = SessionManager()
        self.login_mgr = LoginManager(self.session)
        self.browser = BrowserService(self.session)
        self.scanner = TaskScanner()
        self.classifier = TaskClassifier()
        self.planner = TaskPlanner(LLMClient())
        self.executor = TaskExecutor(SafetyChecker())
        self.status = StatusManager(self.db, notify=notify)
        self._loop_task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._otp_provider: OtpProvider | None = None
        self._confirm_events: dict[str, asyncio.Event] = {}
        self._confirmed: set[str] = set()

    def set_otp_provider(self, provider: OtpProvider) -> None:
        self._otp_provider = provider

    def submit_otp(self, code: str) -> None:
        self.login_mgr.submit_otp(code)

    def approve_task(self, task_id: str) -> None:
        self._confirmed.add(task_id)
        ev = self._confirm_events.get(task_id)
        if ev:
            ev.set()

    async def start_browser(self) -> None:
        await self.browser.start()
        self.status.set_session(self.session.state)

    async def stop_browser(self) -> None:
        await self.browser.stop()

    async def ensure_session(self, login_url: str | None = None) -> SessionState:
        page = await self.browser.start()
        url = login_url or self.settings.default_task_url
        if url:
            await page.goto(url, wait_until="domcontentloaded")
        state = await self.session.validate(page)
        self.status.set_session(state)
        if state == SessionState.VALID:
            await self.browser.save_session()
            return state

        if not (self.settings.site_email and self.settings.site_password) and not url:
            self.status.set_session(SessionState.INVALID)
            return SessionState.INVALID

        target = login_url or url
        if not target:
            return state

        async def otp_provider(prompt: str) -> str | None:
            await self.status.broadcast(f"🔐 {prompt}")
            if self._otp_provider:
                return await self._otp_provider(prompt)
            return await self.login_mgr.wait_otp(300)

        state = await self.login_mgr.login(
            page,
            url=target,
            otp_provider=otp_provider,
        )
        if state == SessionState.VALID:
            await self.browser.save_session()
        self.status.set_session(state)
        return state

    async def add_task(self, task: Task) -> Task:
        task.max_retries = self.settings.max_retries
        task = self.classifier.classify(task)
        if task.kind == TaskKind.UNSUPPORTED:
            task.status = TaskStatus.SKIPPED
            task.result_note = "unsupported task type"
        elif task.kind == TaskKind.MANUAL:
            task.status = TaskStatus.MANUAL_REQUIRED
            task.result_note = "classified as manual"
        else:
            task.status = TaskStatus.PENDING
        await self.db.upsert_task(task)
        await self.db.log_event("task_added", task_id=task.id, payload={"kind": task.kind.value})
        return task

    async def scan(self, url: str | None = None) -> list[Task]:
        page = await self.browser.start()
        target = url or self.settings.default_task_url
        if not target:
            raise ValueError("No URL to scan. Set DEFAULT_TASK_URL or pass url.")
        await page.goto(target, wait_until="domcontentloaded")
        await page.wait_for_timeout(1000)
        found = await self.scanner.scan_page(page, source_url=target)
        saved: list[Task] = []
        for t in found:
            # skip exact title duplicates pending/queued/running
            existing = await self.db.list_tasks(limit=200)
            if any(
                e.title.strip().lower() == t.title.strip().lower()
                and e.status in {TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.WAITING_USER}
                for e in existing
            ):
                continue
            saved.append(await self.add_task(t))
        self.status.mark_scanned()
        await self.status.refresh_counts()
        await self.status.broadcast(f"🔎 Scan selesai: {len(saved)} task baru dari {target}")
        return saved

    async def process_one(self, task: Task | None = None) -> Task | None:
        task = task or await self.db.next_runnable()
        if not task:
            return None

        page = await self.browser.start()
        self.status.set_current_task(task.id)
        self.status.set_running(True, f"running {task.id}")
        task.status = TaskStatus.RUNNING
        await self.db.upsert_task(task)

        # session gate
        state = await self.session.validate(page)
        self.status.set_session(state)
        if state in {SessionState.INVALID, SessionState.LOGGED_OUT, SessionState.UNKNOWN}:
            if task.url or self.settings.default_task_url:
                state = await self.ensure_session(task.url or self.settings.default_task_url)
            if state != SessionState.VALID:
                task.status = TaskStatus.WAITING_USER
                task.result_note = "login required"
                await self.db.upsert_task(task)
                await self.status.on_task_result(task)
                self.status.set_current_task(None)
                return task

        # plan
        page_text = ""
        try:
            if task.url:
                await page.goto(task.url, wait_until="domcontentloaded")
            page_text = await page.inner_text("body")
        except Exception:
            page_text = ""
        task = await self.planner.analyze_and_plan(task, page_text=page_text)
        await self.db.upsert_task(task)

        # safety pre-check may need approve
        verdict = self.executor.safety.check(task)
        if verdict.require_confirm and task.id not in self._confirmed:
            task.status = TaskStatus.WAITING_USER
            task.result_note = verdict.reason
            await self.db.upsert_task(task)
            ev = asyncio.Event()
            self._confirm_events[task.id] = ev
            await self.status.broadcast(
                f"⚠️ Confirm needed for `{task.title}` (`{task.id}`)\n"
                f"Reason: {verdict.reason}\n"
                f"/approve {task.id} atau /skip {task.id}"
            )
            try:
                await asyncio.wait_for(ev.wait(), timeout=600)
            except asyncio.TimeoutError:
                task.status = TaskStatus.MANUAL_REQUIRED
                task.result_note = "confirm timeout"
                await self.db.upsert_task(task)
                await self.status.on_task_result(task)
                self.status.set_current_task(None)
                return task
            finally:
                self._confirm_events.pop(task.id, None)
            if task.id not in self._confirmed:
                task.status = TaskStatus.SKIPPED
                task.result_note = "skipped by user"
                await self.db.upsert_task(task)
                await self.status.on_task_result(task)
                self.status.set_current_task(None)
                return task

        result = await self.executor.execute(page, task, screenshot_fn=self.browser.screenshot)
        task = self.executor.apply_result(task, result)
        await self.db.upsert_task(task)
        await self.db.log_event(
            "task_finished",
            task_id=task.id,
            payload={"status": task.status.value, "note": task.result_note},
        )
        await self.status.on_task_result(task)
        await self.browser.save_session()
        self.status.set_current_task(None)
        return task

    async def skip_task(self, task_id: str) -> Task | None:
        task = await self.db.get_task(task_id)
        if not task:
            return None
        task.status = TaskStatus.SKIPPED
        task.result_note = "skipped by user"
        await self.db.upsert_task(task)
        ev = self._confirm_events.get(task_id)
        if ev:
            ev.set()
        await self.status.on_task_result(task)
        return task

    async def run_loop(self) -> None:
        self._stop.clear()
        self.status.set_running(True, "loop started")
        await self.status.broadcast("🚀 Agent loop started")
        await self.start_browser()
        try:
            while not self._stop.is_set():
                try:
                    if self.settings.default_task_url:
                        # light session keep-alive / optional scan each cycle if queue empty
                        nxt = await self.db.next_runnable()
                        if not nxt:
                            try:
                                await self.scan()
                            except Exception as exc:
                                log.warning("scan cycle error: %s", exc)
                    processed = await self.process_one()
                    if not processed:
                        self.status.set_running(True, "idle — waiting tasks")
                        try:
                            await asyncio.wait_for(self._stop.wait(), timeout=self.settings.scan_interval_sec)
                        except asyncio.TimeoutError:
                            pass
                    else:
                        await asyncio.sleep(1)
                except Exception as exc:
                    log.exception("loop error: %s", exc)
                    await self.status.broadcast(f"💥 Loop error: `{exc}`")
                    await asyncio.sleep(5)
        finally:
            self.status.set_running(False, "loop stopped")
            await self.stop_browser()
            await self.status.broadcast("🛑 Agent loop stopped")

    def start_background(self) -> None:
        if self._loop_task and not self._loop_task.done():
            return
        self._loop_task = asyncio.create_task(self.run_loop(), name="agent-loop")

    async def stop(self) -> None:
        self._stop.set()
        if self._loop_task:
            try:
                await asyncio.wait_for(self._loop_task, timeout=30)
            except Exception:
                self._loop_task.cancel()
            self._loop_task = None
