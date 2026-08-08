"""SQLite task database."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import aiosqlite

from .config import ROOT, get_settings
from .models import Task, TaskKind, TaskStatus, TaskStep, utcnow


SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    url TEXT DEFAULT '',
    source TEXT DEFAULT 'scanner',
    kind TEXT DEFAULT 'auto',
    status TEXT DEFAULT 'pending',
    priority INTEGER DEFAULT 100,
    steps_json TEXT DEFAULT '[]',
    metadata_json TEXT DEFAULT '{}',
    retries INTEGER DEFAULT 0,
    max_retries INTEGER DEFAULT 3,
    last_error TEXT,
    result_note TEXT,
    screenshot_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT,
    level TEXT DEFAULT 'info',
    message TEXT NOT NULL,
    payload_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_priority ON tasks(priority, created_at);
"""


def _db_path() -> Path:
    p = Path(get_settings().database_path)
    return p if p.is_absolute() else ROOT / p


def _task_to_row(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "url": task.url,
        "source": task.source,
        "kind": task.kind.value,
        "status": task.status.value,
        "priority": task.priority,
        "steps_json": json.dumps([s.model_dump() for s in task.steps]),
        "metadata_json": json.dumps(task.metadata),
        "retries": task.retries,
        "max_retries": task.max_retries,
        "last_error": task.last_error,
        "result_note": task.result_note,
        "screenshot_path": task.screenshot_path,
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
    }


def _row_to_task(row: aiosqlite.Row) -> Task:
    steps_raw = json.loads(row["steps_json"] or "[]")
    return Task(
        id=row["id"],
        title=row["title"],
        description=row["description"] or "",
        url=row["url"] or "",
        source=row["source"] or "scanner",
        kind=TaskKind(row["kind"]),
        status=TaskStatus(row["status"]),
        priority=row["priority"],
        steps=[TaskStep(**s) for s in steps_raw],
        metadata=json.loads(row["metadata_json"] or "{}"),
        retries=row["retries"],
        max_retries=row["max_retries"],
        last_error=row["last_error"],
        result_note=row["result_note"],
        screenshot_path=row["screenshot_path"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
    )


class TaskDB:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or _db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    async def connect(self) -> aiosqlite.Connection:
        db = await aiosqlite.connect(self.path)
        db.row_factory = aiosqlite.Row
        await db.executescript(SCHEMA)
        await db.commit()
        return db

    async def upsert_task(self, task: Task) -> None:
        task.touch()
        row = _task_to_row(task)
        async with await self.connect() as db:
            await db.execute(
                """
                INSERT INTO tasks (
                    id, title, description, url, source, kind, status, priority,
                    steps_json, metadata_json, retries, max_retries, last_error,
                    result_note, screenshot_path, created_at, updated_at, finished_at
                ) VALUES (
                    :id, :title, :description, :url, :source, :kind, :status, :priority,
                    :steps_json, :metadata_json, :retries, :max_retries, :last_error,
                    :result_note, :screenshot_path, :created_at, :updated_at, :finished_at
                )
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    description=excluded.description,
                    url=excluded.url,
                    source=excluded.source,
                    kind=excluded.kind,
                    status=excluded.status,
                    priority=excluded.priority,
                    steps_json=excluded.steps_json,
                    metadata_json=excluded.metadata_json,
                    retries=excluded.retries,
                    max_retries=excluded.max_retries,
                    last_error=excluded.last_error,
                    result_note=excluded.result_note,
                    screenshot_path=excluded.screenshot_path,
                    updated_at=excluded.updated_at,
                    finished_at=excluded.finished_at
                """,
                row,
            )
            await db.commit()

    async def get_task(self, task_id: str) -> Task | None:
        async with await self.connect() as db:
            cur = await db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
            row = await cur.fetchone()
            return _row_to_task(row) if row else None

    async def list_tasks(
        self,
        status: TaskStatus | None = None,
        limit: int = 50,
    ) -> list[Task]:
        async with await self.connect() as db:
            if status:
                cur = await db.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY priority ASC, created_at ASC LIMIT ?",
                    (status.value, limit),
                )
            else:
                cur = await db.execute(
                    "SELECT * FROM tasks ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                )
            rows = await cur.fetchall()
            return [_row_to_task(r) for r in rows]

    async def next_runnable(self) -> Task | None:
        async with await self.connect() as db:
            cur = await db.execute(
                """
                SELECT * FROM tasks
                WHERE status IN ('pending', 'queued')
                  AND kind = 'auto'
                ORDER BY priority ASC, created_at ASC
                LIMIT 1
                """
            )
            row = await cur.fetchone()
            return _row_to_task(row) if row else None

    async def counts(self) -> dict[str, int]:
        async with await self.connect() as db:
            cur = await db.execute(
                "SELECT status, COUNT(*) AS c FROM tasks GROUP BY status"
            )
            rows = await cur.fetchall()
            return {r["status"]: r["c"] for r in rows}

    async def log_event(
        self,
        message: str,
        task_id: str | None = None,
        level: str = "info",
        payload: dict | None = None,
    ) -> None:
        async with await self.connect() as db:
            await db.execute(
                """
                INSERT INTO events (task_id, level, message, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    level,
                    message,
                    json.dumps(payload or {}),
                    utcnow().isoformat(),
                ),
            )
            await db.commit()

    async def set_kv(self, key: str, value: str) -> None:
        async with await self.connect() as db:
            await db.execute(
                """
                INSERT INTO kv(key, value, updated_at) VALUES(?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, value, utcnow().isoformat()),
            )
            await db.commit()

    async def get_kv(self, key: str, default: str | None = None) -> str | None:
        async with await self.connect() as db:
            cur = await db.execute("SELECT value FROM kv WHERE key = ?", (key,))
            row = await cur.fetchone()
            return row["value"] if row else default
