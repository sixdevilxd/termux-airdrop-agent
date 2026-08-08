"""Optional LLM helper for requirement analysis / planning."""

from __future__ import annotations

import json
from typing import Any

import httpx

from .config import get_settings
from .logger import setup_logger

log = setup_logger("llm")


class LLMClient:
    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def enabled(self) -> bool:
        p = self.settings.llm_provider.lower()
        if p in ("", "none", "off", "false"):
            return False
        if p in ("openai", "agentrouter", "custom"):
            return bool(self.settings.openai_api_key)
        if p == "openrouter":
            return bool(self.settings.openrouter_api_key)
        if p == "groq":
            return bool(self.settings.groq_api_key)
        return False

    def _endpoint(self) -> tuple[str, str, str]:
        p = self.settings.llm_provider.lower()
        if p == "openrouter":
            return (
                "https://openrouter.ai/api/v1/chat/completions",
                self.settings.openrouter_api_key,
                self.settings.openrouter_model,
            )
        if p == "groq":
            return (
                "https://api.groq.com/openai/v1/chat/completions",
                self.settings.groq_api_key,
                self.settings.groq_model,
            )
        if p == "agentrouter":
            base = (self.settings.openai_base_url or "https://agentrouter.org/v1").rstrip("/")
            return (
                f"{base}/chat/completions",
                self.settings.openai_api_key,
                self.settings.openai_model or "claude-opus-4-8",
            )
        return (
            f"{self.settings.openai_base_url.rstrip('/')}/chat/completions",
            self.settings.openai_api_key,
            self.settings.openai_model,
        )

    async def chat(self, system: str, user: str, temperature: float = 0.2) -> str:
        if not self.enabled:
            return ""
        url, key, model = self._endpoint()
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                r = await client.post(url, headers=headers, json=payload)
                r.raise_for_status()
                data = r.json()
                return data["choices"][0]["message"]["content"]
        except Exception as exc:
            log.warning("llm chat failed: %s", exc)
            return ""

    async def plan_steps(self, title: str, description: str, page_text: str) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        system = (
            "You are a browser task planner for airdrop/quest UIs. "
            "Return ONLY valid JSON list of steps. Each step: "
            '{"action":"click|input|scroll|wait|navigate|press","selector":"css optional",'
            '"value":"optional","url":"optional","description":"short","optional":false}. '
            "Never include wallet signing, seed phrases, payments, or transfers. "
            "Prefer robust text/role selectors in description if CSS unknown."
        )
        user = (
            f"TASK TITLE: {title}\n"
            f"TASK DESC: {description}\n"
            f"PAGE TEXT (truncated):\n{page_text[:4000]}\n"
        )
        raw = await self.chat(system, user)
        if not raw:
            return []
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.startswith("json"):
                raw = raw[4:].strip()
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and "steps" in data:
                data = data["steps"]
            if isinstance(data, list):
                return data
        except Exception as exc:
            log.warning("failed parse plan json: %s", exc)
        return []
