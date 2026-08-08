"""Execute planned browser actions and verify results."""

from __future__ import annotations

from .config import get_settings
from .logger import setup_logger
from .models import ActionType, ExecutionResult, Task, TaskStatus, utcnow
from .safety import SafetyChecker

log = setup_logger("executor")


class TaskExecutor:
    def __init__(self, safety: SafetyChecker | None = None) -> None:
        self.settings = get_settings()
        self.safety = safety or SafetyChecker()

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
        if step.action == ActionType.NAVIGATE:
            url = step.url or step.value
            if not url:
                raise ValueError("navigate missing url")
            await page.goto(url, wait_until="domcontentloaded", timeout=t)
            await page.wait_for_timeout(800)
        elif step.action == ActionType.CLICK:
            if not step.selector:
                raise ValueError("click missing selector")
            await self._click(page, step.selector, t)
            await page.wait_for_timeout(500)
        elif step.action == ActionType.INPUT:
            if not step.selector or step.value is None:
                raise ValueError("input missing selector/value")
            await self._input(page, step.selector, step.value, t)
        elif step.action == ActionType.SCROLL:
            delta = int(step.value or 800)
            await page.mouse.wheel(0, delta)
            await page.wait_for_timeout(300)
        elif step.action == ActionType.WAIT:
            ms = int(step.value or 1000)
            await page.wait_for_timeout(ms)
        elif step.action == ActionType.PRESS:
            key = step.value or "Enter"
            await page.keyboard.press(key)
        elif step.action == ActionType.SELECT:
            if not step.selector or step.value is None:
                raise ValueError("select missing selector/value")
            await page.locator(step.selector).first.select_option(step.value, timeout=t)
        elif step.action == ActionType.SCREENSHOT:
            path = await screenshot_fn(step.value or "step")
            step.description = f"screenshot:{path}"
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
        ]
        fail_words = [
            "failed",
            "error",
            "try again",
            "not eligible",
            "unauthorized",
            "session expired",
            "captcha",
        ]
        if any(w in text for w in fail_words):
            return False, "page shows failure keywords"
        if any(w in text for w in success_words):
            return True, "page shows success keywords"
        # soft success if no hard failure after actions
        return True, "no hard failure detected (soft success)"

    async def execute(self, page, task: Task, screenshot_fn) -> ExecutionResult:
        verdict = self.safety.check(task)
        if not verdict.allowed:
            status = (
                TaskStatus.MANUAL_REQUIRED
                if verdict.require_confirm or verdict.risky
                else TaskStatus.SKIPPED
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
                if not step.optional:
                    shot = None
                    try:
                        shot = await screenshot_fn(f"{task.id}_fail_{idx}")
                        last_shot = shot
                    except Exception:
                        pass
                    # captcha / human checks -> manual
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
            return ExecutionResult(
                ok=True,
                status=TaskStatus.SUCCESS,
                message=note,
                screenshot_path=last_shot,
                details={"soft_errors": errors},
            )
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
