"""Execute planned browser actions and verify results — report every action."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .config import get_settings
from .logger import setup_logger
from .models import ActionType, ExecutionResult, Task, TaskStatus, utcnow
from .safety import SafetyChecker

if TYPE_CHECKING:
    from .reporter import ActionReporter

log = setup_logger("executor")


class TaskExecutor:
    def __init__(
        self,
        safety: SafetyChecker | None = None,
        reporter: "ActionReporter | None" = None,
    ) -> None:
        self.settings = get_settings()
        self.safety = safety or SafetyChecker()
        self.reporter = reporter

    def set_reporter(self, reporter: "ActionReporter | None") -> None:
        self.reporter = reporter

    async def _report(self, title: str, detail: str = "", level: str = "run", photo: str | None = None) -> None:
        if self.reporter:
            await self.reporter.action(title, detail, photo=photo, level=level)
        else:
            log.info("%s | %s", title, detail)

    async def _click(self, page, selector: str, timeout_ms: int) -> None:
        loc = page.locator(selector).first
        await loc.wait_for(state="visible", timeout=timeout_ms)
        await loc.click(timeout=timeout_ms)

    async def _input(self, page, selector: str, value: str, timeout_ms: int) -> None:
        loc = page.locator(selector).first
        await loc.wait_for(state="visible", timeout=timeout_ms)
        await loc.fill(value, timeout=timeout_ms)

    async def _run_step(self, page, step, screenshot_fn) -> None:
        t = step.timeout_ms
        label = step.description or step.action.value
        if step.action == ActionType.NAVIGATE:
            url = step.url or step.value
            if not url:
                raise ValueError("navigate missing url")
            await self._report("NAVIGATE", url, level="run")
            await page.goto(url, wait_until="domcontentloaded", timeout=t)
            await page.wait_for_timeout(800)
        elif step.action == ActionType.CLICK:
            if not step.selector:
                raise ValueError("click missing selector")
            await self._report("CLICK", f"{label}\n`{step.selector}`", level="run")
            await self._click(page, step.selector, t)
            await page.wait_for_timeout(500)
        elif step.action == ActionType.INPUT:
            if not step.selector or step.value is None:
                raise ValueError("input missing selector/value")
            shown = step.value if len(step.value) < 40 else step.value[:37] + "..."
            await self._report("INPUT", f"{label}\n`{step.selector}` = `{shown}`", level="run")
            await self._input(page, step.selector, step.value, t)
        elif step.action == ActionType.SCROLL:
            delta = int(step.value or 800)
            await self._report("SCROLL", f"delta={delta}", level="run")
            await page.mouse.wheel(0, delta)
            await page.wait_for_timeout(300)
        elif step.action == ActionType.WAIT:
            ms = int(step.value or 1000)
            await self._report("WAIT", f"{ms}ms", level="wait")
            await page.wait_for_timeout(ms)
        elif step.action == ActionType.PRESS:
            key = step.value or "Enter"
            await self._report("PRESS", key, level="run")
            await page.keyboard.press(key)
        elif step.action == ActionType.SELECT:
            if not step.selector or step.value is None:
                raise ValueError("select missing selector/value")
            await self._report("SELECT", f"{step.selector} -> {step.value}", level="run")
            await page.locator(step.selector).first.select_option(step.value, timeout=t)
        elif step.action == ActionType.SCREENSHOT:
            path = await screenshot_fn(step.value or "step")
            step.description = f"screenshot:{path}"
            await self._report("SCREENSHOT", path, level="info", photo=path)
        else:
            raise ValueError(f"unsupported action {step.action}")

    async def _verify_success(self, page, task: Task) -> tuple[bool, str]:
        try:
            text = (await page.inner_text("body")).lower()
        except Exception:
            text = ""
        success_words = [
            "success",
            "completed",
            "claimed",
            "done",
            "verified",
            "congrat",
            "reward received",
            "already claimed",
            "check-in successful",
            "finished",
            "berhasil",
            "selesai",
        ]
        fail_words = [
            "failed",
            "error",
            "try again",
            "not eligible",
            "unauthorized",
            "session expired",
            "captcha",
            "gagal",
        ]
        if any(w in text for w in fail_words):
            return False, "page shows failure keywords"
        if any(w in text for w in success_words):
            return True, "page shows success keywords"
        return True, "no hard failure detected (soft success)"

    async def execute(self, page, task: Task, screenshot_fn) -> ExecutionResult:
        await self._report(
            f"Kerjakan misi: {task.title}",
            f"id=`{task.id}` | steps={len(task.steps)} | {task.url}",
            level="run",
        )
        verdict = self.safety.check(task)
        if not verdict.allowed:
            status = (
                TaskStatus.MANUAL_REQUIRED
                if verdict.require_confirm or verdict.risky
                else TaskStatus.SKIPPED
            )
            await self._report(
                "Safety block",
                verdict.reason,
                level="warn",
            )
            return ExecutionResult(
                ok=False,
                status=status,
                message=verdict.reason,
                needs_user=verdict.require_confirm,
                user_prompt=(
                    f"Task risky/blocked: {task.title}\nReason: {verdict.reason}\n"
                    f"Approve with /approve {task.id} or skip with /skip {task.id}"
                    if verdict.require_confirm
                    else None
                ),
            )

        if not task.steps:
            await self._report("Tidak ada langkah", task.title, level="err")
            return ExecutionResult(
                ok=False,
                status=TaskStatus.FAILED,
                message="no steps planned",
            )

        last_shot = None
        errors: list[str] = []
        for idx, step in enumerate(task.steps):
            try:
                log.info("task %s step %d/%d %s", task.id, idx + 1, len(task.steps), step.action.value)
                await self._run_step(
                    page,
                    step,
                    screenshot_fn=lambda name, i=idx: screenshot_fn(f"{task.id}_{i}_{name}"),
                )
                if step.action == ActionType.SCREENSHOT and step.description.startswith("screenshot:"):
                    last_shot = step.description.split(":", 1)[1]
            except Exception as exc:
                msg = f"step{idx}:{step.action.value}:{exc}"
                log.warning(msg)
                errors.append(msg)
                await self._report(f"Step gagal ({idx + 1})", msg, level="err")
                if not step.optional:
                    shot = None
                    try:
                        shot = await screenshot_fn(f"{task.id}_fail_{idx}")
                        last_shot = shot
                    except Exception:
                        pass
                    err_l = str(exc).lower()
                    if "captcha" in err_l or "timeout" in err_l:
                        return ExecutionResult(
                            ok=False,
                            status=TaskStatus.MANUAL_REQUIRED,
                            message=msg,
                            screenshot_path=last_shot,
                            needs_user=True,
                            user_prompt=f"Manual help needed for `{task.title}`\nError: {msg}",
                        )
                    return ExecutionResult(
                        ok=False,
                        status=TaskStatus.FAILED,
                        message=msg,
                        screenshot_path=last_shot,
                    )

        ok, note = await self._verify_success(page, task)
        if not last_shot:
            try:
                last_shot = await screenshot_fn(f"{task.id}_final")
            except Exception:
                pass

        if ok:
            await self._report(f"Misi selesai: {task.title}", note, level="ok", photo=last_shot)
            return ExecutionResult(
                ok=True,
                status=TaskStatus.SUCCESS,
                message=note,
                screenshot_path=last_shot,
                details={"soft_errors": errors},
            )
        await self._report(f"Misi gagal: {task.title}", note, level="err", photo=last_shot)
        return ExecutionResult(
            ok=False,
            status=TaskStatus.FAILED,
            message=note,
            screenshot_path=last_shot,
            details={"soft_errors": errors},
        )

    def apply_result(self, task: Task, result: ExecutionResult) -> Task:
        task.status = result.status
        task.result_note = result.message
        task.screenshot_path = result.screenshot_path
        task.touch()
        if result.ok:
            task.finished_at = utcnow()
            task.last_error = None
        else:
            task.last_error = result.message
            if result.status == TaskStatus.FAILED:
                task.retries += 1
                if task.retries < task.max_retries:
                    task.status = TaskStatus.QUEUED
                    task.result_note = f"retry {task.retries}/{task.max_retries}: {result.message}"
                else:
                    task.status = TaskStatus.MANUAL_REQUIRED
                    task.finished_at = utcnow()
            elif result.status in (TaskStatus.MANUAL_REQUIRED, TaskStatus.SKIPPED, TaskStatus.WAITING_USER):
                task.finished_at = utcnow() if result.status != TaskStatus.WAITING_USER else None
        return task
