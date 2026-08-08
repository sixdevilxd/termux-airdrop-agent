"""Core AI Web Task Agent — full mission pipeline."""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from .browser import BrowserService
from .classifier import TaskClassifier
from .config import ensure_data_dirs, get_settings
from .context_brain import ContextBrain
from .db import TaskDB
from .executor import TaskExecutor
from .llm import LLMClient
from .login_manager import LoginManager
from .logger import setup_logger
from .models import SessionState, Task, TaskKind, TaskStatus
from .planner import TaskPlanner
from .reporter import ActionReporter
from .safety import SafetyChecker
from .scanner import TaskScanner
from .session_manager import SessionManager
from .status_manager import StatusManager

log = setup_logger("agent")

OtpProvider = Callable[[str], Awaitable[str | None]]
NotifyFn = Callable[[str, str | None], Awaitable[None]]


class WebTaskAgent:
    """
    Alur utama yang user minta:
      1. Masuk web tertentu
      2. Login Gmail + password
      3. Minta OTP ke user (Telegram/Termux)
      4. Scan misi/quest/task + pahami konteks
      5. Kerjakan semua misi yang auto
      6. Report setiap action ke Telegram + Termux
    """

    def __init__(self, notify: NotifyFn | None = None) -> None:
        ensure_data_dirs()
        self.settings = get_settings()
        self.db = TaskDB()
        self.reporter = ActionReporter(notify=notify)
        self.session = SessionManager()
        self.login_mgr = LoginManager(self.session, reporter=self.reporter)
        self.browser = BrowserService(self.session)
        self.scanner = TaskScanner()
        self.classifier = TaskClassifier()
        self.llm = LLMClient()
        self.brain = ContextBrain(self.llm)
        self.planner = TaskPlanner(self.llm)
        self.executor = TaskExecutor(SafetyChecker(), reporter=self.reporter)
        self.status = StatusManager(self.db, notify=notify, reporter=self.reporter)
        self._loop_task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._otp_provider: OtpProvider | None = None
        self._confirm_events: dict[str, asyncio.Event] = {}
        self._confirmed: set[str] = set()
        self._mission_url: str = self.settings.default_task_url or ""

    def set_notify(self, notify: NotifyFn | None) -> None:
        self.reporter.set_notify(notify)
        self.status.notify = notify
        self.status.reporter = self.reporter
        self.login_mgr.set_reporter(self.reporter)
        self.executor.set_reporter(self.reporter)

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

    async def ensure_session(
        self,
        login_url: str | None = None,
        email: str | None = None,
        password: str | None = None,
    ) -> SessionState:
        page = await self.browser.start()
        url = login_url or self._mission_url or self.settings.default_task_url
        if not url:
            await self.reporter.action("URL kosong", "Kasih URL web target", level="err")
            return SessionState.INVALID

        # quick validate if already on site
        try:
            await page.goto(url, wait_until="domcontentloaded")
            state = await self.session.validate(page)
            self.status.set_session(state)
            if state == SessionState.VALID:
                await self.browser.save_session()
                await self.reporter.action("Session masih valid", url, level="ok")
                return state
        except Exception as exc:
            await self.reporter.action("Gagal buka URL awal", str(exc), level="warn")

        async def otp_provider(prompt: str) -> str | None:
            await self.reporter.action("Menunggu OTP dari user", prompt, level="wait")
            if self._otp_provider:
                return await self._otp_provider(prompt)
            return await self.login_mgr.wait_otp(300)

        state = await self.login_mgr.login(
            page,
            url=url,
            email=email,
            password=password,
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
        target = url or self._mission_url or self.settings.default_task_url
        if not target:
            raise ValueError("No URL to scan. Set DEFAULT_TASK_URL or pass url.")
        await self.reporter.action("Scan misi/quest/task", target, level="scan")
        await page.goto(target, wait_until="domcontentloaded")
        await page.wait_for_timeout(1000)
        found = await self.scanner.scan_page(page, source_url=target)
        saved: list[Task] = []
        existing = await self.db.list_tasks(limit=300)
        existing_titles = {
            e.title.strip().lower()
            for e in existing
            if e.status
            in {
                TaskStatus.PENDING,
                TaskStatus.QUEUED,
                TaskStatus.RUNNING,
                TaskStatus.WAITING_USER,
                TaskStatus.SUCCESS,
            }
        }
        for t in found:
            if t.title.strip().lower() in existing_titles:
                continue
            saved.append(await self.add_task(t))
            await self.reporter.action(
                f"Task baru: {t.title[:80]}",
                f"`{saved[-1].id}` · kind=`{saved[-1].kind.value}` · status=`{saved[-1].status.value}`",
                level="scan",
            )
        self.status.mark_scanned()
        await self.status.refresh_counts()
        await self.reporter.action(
            "Scan selesai",
            f"{len(saved)} task baru dari {target}",
            level="ok",
        )
        return saved

    async def understand_task(self, task: Task) -> Task:
        page = await self.browser.start()
        page_text = ""
        try:
            if task.url:
                await page.goto(task.url, wait_until="domcontentloaded")
                await page.wait_for_timeout(600)
            page_text = await page.inner_text("body")
        except Exception as exc:
            page_text = ""
            await self.reporter.action("Gagal baca halaman misi", str(exc), level="warn")

        await self.reporter.action(
            f"Pahami konteks: {task.title[:80]}",
            "AI/heuristic menganalisis requirement misi…",
            level="brain",
        )
        ctx = await self.brain.understand(task, page_text=page_text)
        await self.reporter.action(
            f"Konteks misi `{task.id}`",
            self.brain.format_report(ctx),
            level="brain",
        )
        task = await self.planner.analyze_and_plan(task, page_text=page_text)
        await self.db.upsert_task(task)
        await self.reporter.action(
            f"Rencana siap: {task.title[:60]}",
            f"{len(task.steps)} langkah · plan=`{task.metadata.get('plan_source', '-')}`",
            level="ok",
        )
        return task

    async def process_one(self, task: Task | None = None) -> Task | None:
        task = task or await self.db.next_runnable()
        if not task:
            return None

        page = await self.browser.start()
        self.status.set_current_task(task.id)
        self.status.set_running(True, f"running {task.id}")
        task.status = TaskStatus.RUNNING
        await self.db.upsert_task(task)
        await self.reporter.action(
            f"Mulai task `{task.id}`",
            task.title,
            level="run",
        )

        state = await self.session.validate(page)
        self.status.set_session(state)
        if state in {SessionState.INVALID, SessionState.LOGGED_OUT, SessionState.UNKNOWN}:
            if task.url or self._mission_url or self.settings.default_task_url:
                state = await self.ensure_session(
                    task.url or self._mission_url or self.settings.default_task_url
                )
            if state != SessionState.VALID:
                task.status = TaskStatus.WAITING_USER
                task.result_note = "login required"
                await self.db.upsert_task(task)
                await self.status.on_task_result(task)
                self.status.set_current_task(None)
                return task

        if not task.steps or not task.metadata.get("context"):
            task = await self.understand_task(task)

        verdict = self.executor.safety.check(task)
        if verdict.require_confirm and task.id not in self._confirmed:
            task.status = TaskStatus.WAITING_USER
            task.result_note = verdict.reason
            await self.db.upsert_task(task)
            ev = asyncio.Event()
            self._confirm_events[task.id] = ev
            await self.reporter.action(
                "Butuh konfirmasi user",
                f"`{task.title}` (`{task.id}`)\n{verdict.reason}\n/approve {task.id} atau /skip {task.id}",
                level="wait",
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

    async def run_all_pending(self, limit: int = 50) -> dict[str, int]:
        """Kerjakan semua task auto sampai habis / limit."""
        await self.reporter.phase("KERJAKAN SEMUA MISI", f"limit={limit}")
        stats = {"success": 0, "failed": 0, "manual": 0, "skipped": 0, "processed": 0}
        for _ in range(limit):
            if self._stop.is_set():
                break
            task = await self.db.next_runnable()
            if not task:
                break
            done = await self.process_one(task)
            stats["processed"] += 1
            if not done:
                break
            if done.status == TaskStatus.SUCCESS:
                stats["success"] += 1
            elif done.status == TaskStatus.FAILED:
                stats["failed"] += 1
            elif done.status == TaskStatus.MANUAL_REQUIRED:
                stats["manual"] += 1
            elif done.status == TaskStatus.SKIPPED:
                stats["skipped"] += 1
            elif done.status == TaskStatus.QUEUED:
                # retry later in loop
                continue
            await asyncio.sleep(0.5)

        await self.reporter.action(
            "Semua misi auto selesai diproses",
            (
                f"processed={stats['processed']} ok={stats['success']} "
                f"fail={stats['failed']} manual={stats['manual']} skip={stats['skipped']}"
            ),
            level="done",
        )
        await self.status.refresh_counts()
        return stats

    async def start_mission(
        self,
        url: str,
        email: str | None = None,
        password: str | None = None,
        do_all: bool = True,
    ) -> dict:
        """
        FULL FLOW yang user minta:
        masuk web → login gmail/pass → OTP → scan → pahami konteks → kerjakan semua → report
        """
        self._stop.clear()
        self._mission_url = url
        await self.reporter.phase("START MISSION", url)
        await self.start_browser()

        # 1-3 login + otp
        await self.reporter.phase("LOGIN", "Gmail/email + password (+ OTP jika diminta)")
        state = await self.ensure_session(login_url=url, email=email, password=password)
        if state != SessionState.VALID:
            await self.reporter.action(
                "Mission berhenti — login belum valid",
                f"session={state.value}. Kirim /otp bila diminta, atau cek kredensial.",
                level="err",
            )
            return {"ok": False, "session": state.value, "tasks": 0}

        # 4 scan + understand
        await self.reporter.phase("SCAN + PAHAMI KONTEKS", url)
        tasks = await self.scan(url)
        auto_tasks = [t for t in tasks if t.kind == TaskKind.AUTO and t.status == TaskStatus.PENDING]
        for t in auto_tasks[:20]:
            try:
                await self.understand_task(t)
            except Exception as exc:
                await self.reporter.action(f"Gagal analisis {t.id}", str(exc), level="warn")

        # report manual/unsupported
        manuals = [t for t in tasks if t.kind != TaskKind.AUTO]
        if manuals:
            lines = [f"• `{t.id}` [{t.kind.value}] {t.title[:60]}" for t in manuals[:15]]
            await self.reporter.action(
                f"{len(manuals)} misi manual/unsupported",
                "\n".join(lines) or "-",
                level="warn",
            )

        stats: dict = {"ok": True, "session": state.value, "tasks": len(tasks), "run": {}}
        # 5 do all
        if do_all:
            await self.reporter.phase("EKSEKUSI SEMUA QUEST/TASK/MISI")
            stats["run"] = await self.run_all_pending()
        else:
            await self.reporter.action(
                "Scan selesai — belum auto-run",
                "Kirim /doall untuk kerjakan semua, atau /next satu per satu",
                level="info",
            )

        await self.reporter.phase("MISSION REPORT", self.status.summary_text())
        return stats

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
        await self.reporter.action("Agent loop started", level="run")
        await self.start_browser()
        try:
            while not self._stop.is_set():
                try:
                    if self.settings.default_task_url or self._mission_url:
                        nxt = await self.db.next_runnable()
                        if not nxt:
                            try:
                                await self.scan(self._mission_url or None)
                            except Exception as exc:
                                log.warning("scan cycle error: %s", exc)
                    processed = await self.process_one()
                    if not processed:
                        self.status.set_running(True, "idle — waiting tasks")
                        try:
                            await asyncio.wait_for(
                                self._stop.wait(), timeout=self.settings.scan_interval_sec
                            )
                        except asyncio.TimeoutError:
                            pass
                    else:
                        await asyncio.sleep(1)
                except Exception as exc:
                    log.exception("loop error: %s", exc)
                    await self.reporter.action("Loop error", str(exc), level="err")
                    await asyncio.sleep(5)
        finally:
            self.status.set_running(False, "loop stopped")
            await self.stop_browser()
            await self.reporter.action("Agent loop stopped", level="done")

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
