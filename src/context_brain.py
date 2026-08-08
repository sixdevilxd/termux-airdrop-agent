"""Understand quest/task context before execution."""

from __future__ import annotations

from typing import Any

from .llm import LLMClient
from .logger import setup_logger
from .models import Task, TaskKind

log = setup_logger("brain")


class ContextBrain:
    """Baca teks misi + halaman, simpulkan apa yang harus dilakukan."""

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm or LLMClient()

    def _heuristic_context(self, task: Task, page_text: str) -> dict[str, Any]:
        blob = f"{task.title}\n{task.description}\n{page_text[:2000]}".lower()
        goal = task.title
        requirements: list[str] = []
        if any(k in blob for k in ("check-in", "check in", "daily")):
            requirements.append("Lakukan daily check-in / klaim harian")
        if "claim" in blob:
            requirements.append("Klik claim reward jika eligible")
        if any(k in blob for k in ("follow", "twitter", "x.com")):
            requirements.append("Follow akun sosial (mungkin perlu tab eksternal)")
        if "join" in blob and ("telegram" in blob or "discord" in blob):
            requirements.append("Join community (bisa manual jika butuh akun luar)")
        if "visit" in blob:
            requirements.append("Visit link lalu kembali verify")
        if "quiz" in blob or "question" in blob:
            requirements.append("Jawab quiz sederhana")
        if "wallet" in blob or "connect" in blob:
            requirements.append("HATI-HATI: ada wallet connect — safety mode")
        if not requirements:
            requirements.append("Selesaikan aksi utama pada kartu misi (klik start/complete/verify)")

        risk = "high" if any(k in blob for k in ("wallet", "sign", "seed", "approve")) else "low"
        return {
            "goal": goal,
            "summary": f"Misi '{task.title}' — {task.description[:180]}",
            "requirements": requirements,
            "risk": risk,
            "source": "heuristic",
        }

    async def understand(self, task: Task, page_text: str = "") -> dict[str, Any]:
        ctx = self._heuristic_context(task, page_text)
        if self.llm.enabled:
            system = (
                "You analyze airdrop/quest tasks. Return short plain text with lines:\n"
                "GOAL: ...\n"
                "NEED: bullet requirements\n"
                "RISK: low|medium|high\n"
                "HOW: one-line how to complete in browser\n"
                "No wallet signing, no seed phrases."
            )
            user = (
                f"TITLE: {task.title}\n"
                f"DESC: {task.description}\n"
                f"URL: {task.url}\n"
                f"PAGE:\n{page_text[:3500]}"
            )
            raw = await self.llm.chat(system, user)
            if raw:
                ctx["llm_analysis"] = raw.strip()
                ctx["source"] = "llm+heuristic"
                for line in raw.splitlines():
                    low = line.lower()
                    if low.startswith("goal:"):
                        ctx["goal"] = line.split(":", 1)[1].strip() or ctx["goal"]
                    if low.startswith("risk:"):
                        ctx["risk"] = line.split(":", 1)[1].strip().lower() or ctx["risk"]
        task.metadata["context"] = ctx
        if ctx.get("risk") == "high" and task.kind == TaskKind.AUTO:
            # keep auto but mark
            task.metadata["risk_flag"] = True
        log.info("context %s risk=%s source=%s", task.id, ctx.get("risk"), ctx.get("source"))
        return ctx

    def format_report(self, ctx: dict[str, Any]) -> str:
        lines = [
            f"*Goal:* {ctx.get('goal', '-')}",
            f"*Risk:* `{ctx.get('risk', '-')}`",
            f"*Source:* `{ctx.get('source', '-')}`",
        ]
        reqs = ctx.get("requirements") or []
        if reqs:
            lines.append("*Need:*")
            for r in reqs[:6]:
                lines.append(f"• {r}")
        if ctx.get("llm_analysis"):
            lines.append("")
            lines.append(ctx["llm_analysis"][:800])
        if ctx.get("summary"):
            lines.insert(0, ctx["summary"][:200])
        return "\n".join(lines)
