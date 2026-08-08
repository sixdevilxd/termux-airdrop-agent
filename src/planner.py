"""AI requirement analysis + task planner."""

from __future__ import annotations

from .llm import LLMClient
from .logger import setup_logger
from .models import ActionType, Task, TaskStep

log = setup_logger("planner")


class TaskPlanner:
    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm or LLMClient()

    def _heuristic_steps(self, task: Task) -> list[TaskStep]:
        title = (task.title + " " + task.description).lower()
        steps: list[TaskStep] = []
        if task.url:
            steps.append(
                TaskStep(
                    action=ActionType.NAVIGATE,
                    url=task.url,
                    description=f"Open {task.url}",
                )
            )

        # common airdrop quest patterns
        click_map = [
            ("check-in", ['button:has-text("Check-in")', 'button:has-text("Check in")', 'button:has-text("CheckIn")']),
            ("check in", ['button:has-text("Check-in")', 'button:has-text("Check in")']),
            ("claim", ['button:has-text("Claim")', 'button:has-text("Claim reward")']),
            ("verify", ['button:has-text("Verify")', 'button:has-text("I\'m done")']),
            ("complete", ['button:has-text("Complete")', 'button:has-text("Mark complete")']),
            ("start", ['button:has-text("Start")', 'button:has-text("Begin")']),
            ("join", ['button:has-text("Join")', 'a:has-text("Join")']),
            ("follow", ['button:has-text("Follow")', 'a:has-text("Follow")']),
            ("like", ['button:has-text("Like")', 'a:has-text("Like")']),
            ("visit", ['a:has-text("Visit")', 'button:has-text("Visit")', 'a:has-text("Open")']),
            ("daily", ['button:has-text("Check-in")', 'button:has-text("Claim")', 'button:has-text("Daily")']),
        ]
        matched = False
        for key, selectors in click_map:
            if key in title:
                matched = True
                for sel in selectors:
                    steps.append(
                        TaskStep(
                            action=ActionType.CLICK,
                            selector=sel,
                            optional=True,
                            description=f"Try click for '{key}': {sel}",
                        )
                    )
                break

        if not matched:
            # generic: try claim / complete / verify buttons
            for sel in [
                'button:has-text("Claim")',
                'button:has-text("Complete")',
                'button:has-text("Verify")',
                'button:has-text("Start")',
                f'button:has-text("{task.title[:40]}")' if task.title else "",
            ]:
                if not sel:
                    continue
                steps.append(
                    TaskStep(
                        action=ActionType.CLICK,
                        selector=sel,
                        optional=True,
                        description=f"Generic click {sel}",
                    )
                )

        steps.append(
            TaskStep(
                action=ActionType.SCREENSHOT,
                description="Capture result screenshot",
            )
        )
        return steps

    async def analyze_and_plan(self, task: Task, page_text: str = "") -> Task:
        """Fill task.steps using LLM if available, else heuristics."""
        if task.steps:
            return task

        llm_steps = []
        if self.llm.enabled and page_text:
            llm_steps = await self.llm.plan_steps(task.title, task.description, page_text)

        steps: list[TaskStep] = []
        for raw in llm_steps:
            try:
                action = ActionType(str(raw.get("action", "click")).lower())
            except Exception:
                continue
            steps.append(
                TaskStep(
                    action=action,
                    selector=raw.get("selector"),
                    value=raw.get("value"),
                    url=raw.get("url"),
                    optional=bool(raw.get("optional", False)),
                    description=str(raw.get("description") or ""),
                )
            )

        if not steps:
            steps = self._heuristic_steps(task)
            task.metadata["plan_source"] = "heuristic"
        else:
            task.metadata["plan_source"] = "llm"
            # ensure navigate first if url present
            if task.url and not any(s.action == ActionType.NAVIGATE for s in steps):
                steps.insert(
                    0,
                    TaskStep(
                        action=ActionType.NAVIGATE,
                        url=task.url,
                        description=f"Open {task.url}",
                    ),
                )

        task.steps = steps
        log.info("planned %s steps=%d source=%s", task.id, len(steps), task.metadata.get("plan_source"))
        return task
