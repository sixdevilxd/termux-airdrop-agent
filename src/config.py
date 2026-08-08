"""Load env + YAML settings."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_allowed_user_id: int = Field(default=0, alias="TELEGRAM_ALLOWED_USER_ID")
    telegram_notify_chat_id: int | None = Field(default=None, alias="TELEGRAM_NOTIFY_CHAT_ID")

    llm_provider: str = Field(default="none", alias="LLM_PROVIDER")
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")
    openrouter_api_key: str = Field(default="", alias="OPENROUTER_API_KEY")
    openrouter_model: str = Field(default="openai/gpt-4o-mini", alias="OPENROUTER_MODEL")
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_model: str = Field(default="llama-3.3-70b-versatile", alias="GROQ_MODEL")

    headless: bool = Field(default=True, alias="HEADLESS")
    browser_channel: str = Field(default="chromium", alias="BROWSER_CHANNEL")
    # Path ke Chromium yang sudah terpasang (Debian proot / Termux tur-repo)
    # Kosong = auto-detect
    chromium_path: str = Field(default="", alias="CHROMIUM_PATH")
    browser_executable_path: str = Field(default="", alias="BROWSER_EXECUTABLE_PATH")
    browser_args: str = Field(default="", alias="BROWSER_ARGS")
    user_data_dir: str = Field(default="./data/browser_profile", alias="USER_DATA_DIR")
    session_dir: str = Field(default="./data/sessions", alias="SESSION_DIR")
    screenshot_dir: str = Field(default="./data/screenshots", alias="SCREENSHOT_DIR")
    default_task_url: str = Field(default="", alias="DEFAULT_TASK_URL")

    safe_mode: bool = Field(default=True, alias="SAFE_MODE")
    max_retries: int = Field(default=3, alias="MAX_RETRIES")
    require_confirm_risky: bool = Field(default=True, alias="REQUIRE_CONFIRM_RISKY")

    scan_interval_sec: int = Field(default=60, alias="SCAN_INTERVAL_SEC")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    database_path: str = Field(default="./data/tasks.db", alias="DATABASE_PATH")

    site_email: str = Field(default="", alias="SITE_EMAIL")
    site_password: str = Field(default="", alias="SITE_PASSWORD")

    http_proxy: str = Field(default="", alias="HTTP_PROXY")
    https_proxy: str = Field(default="", alias="HTTPS_PROXY")

    @property
    def notify_chat_id(self) -> int:
        return self.telegram_notify_chat_id or self.telegram_allowed_user_id

    def resolve_path(self, path: str) -> Path:
        p = Path(path)
        if not p.is_absolute():
            p = ROOT / p
        p.mkdir(parents=True, exist_ok=True) if p.suffix == "" else p.parent.mkdir(
            parents=True, exist_ok=True
        )
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def load_yaml_config() -> dict[str, Any]:
    path = ROOT / "config" / "settings.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def ensure_data_dirs(settings: Settings | None = None) -> None:
    s = settings or get_settings()
    for key in ("user_data_dir", "session_dir", "screenshot_dir"):
        raw = Path(getattr(s, key))
        path = raw if raw.is_absolute() else ROOT / raw
        path.mkdir(parents=True, exist_ok=True)
    db = Path(s.database_path)
    db_path = db if db.is_absolute() else ROOT / db
    db_path.parent.mkdir(parents=True, exist_ok=True)
