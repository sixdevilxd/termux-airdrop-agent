"""Domain models for tasks, sessions, and execution results."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TaskKind(str, Enum):
    AUTO = "auto"
    MANUAL = "manual"
    UNSUPPORTED = "unsupported"


class TaskStatus(str, Enum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    MANUAL_REQUIRED = "manual_required"


class ActionType(str, Enum):
    CLICK = "click"
    INPUT = "input"
    SCROLL = "scroll"
    WAIT = "wait"
    NAVIGATE = "navigate"
    SCREENSHOT = "screenshot"
    SELECT = "select"
    PRESS = "press"


class SessionState(str, Enum):
    UNKNOWN = "unknown"
    VALID = "valid"
    INVALID = "invalid"
    OTP_REQUIRED = "otp_required"
    LOGGED_OUT = "logged_out"


class TaskStep(BaseModel):
    action: ActionType
    selector: str | None = None
    value: str | None = None
    url: str | None = None
    timeout_ms: int = 15000
    optional: bool = False
    description: str = ""


class Task(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    title: str
    description: str = ""
    url: str = ""
    source: str = "scanner"
    kind: TaskKind = TaskKind.AUTO
    status: TaskStatus = TaskStatus.PENDING
    priority: int = 100
    steps: list[TaskStep] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    retries: int = 0
    max_retries: int = 3
    last_error: str | None = None
    result_note: str | None = None
    screenshot_path: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None

    def touch(self) -> None:
        self.updated_at = utcnow()


class ExecutionResult(BaseModel):
    ok: bool
    status: TaskStatus
    message: str = ""
    screenshot_path: str | None = None
    needs_user: bool = False
    user_prompt: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class LoginRequest(BaseModel):
    url: str
    email: str | None = None
    password: str | None = None
    otp: str | None = None


class AgentStatus(BaseModel):
    running: bool = False
    session: SessionState = SessionState.UNKNOWN
    current_task_id: str | None = None
    last_scan_at: datetime | None = None
    pending_count: int = 0
    success_count: int = 0
    failed_count: int = 0
    message: str = "idle"
