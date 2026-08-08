#!/usr/bin/env python3
"""CLI entrypoint for termux-airdrop-agent."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent import WebTaskAgent  # noqa: E402
from src.config import ensure_data_dirs, get_settings  # noqa: E402
from src.logger import setup_logger  # noqa: E402
from src.models import Task  # noqa: E402

log = setup_logger("main")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="termux-airdrop-agent",
        description="AI Web Task Agent for Termux + Telegram (airdrop/quest helper)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("bot", help="Run Telegram control bot (recommended)")
    sub.add_parser("loop", help="Run agent loop without Telegram UI")

    s = sub.add_parser("scan", help="Scan a quest board URL once")
    s.add_argument("url", nargs="?", default=None)

    n = sub.add_parser("next", help="Process one queued auto task")
    n.add_argument("--url-login", default=None, help="Login URL if session invalid")

    a = sub.add_parser("add", help="Add a manual task")
    a.add_argument("title")
    a.add_argument("--url", default="")
    a.add_argument("--desc", default="")

    sub.add_parser("status", help="Print queue status")
    return p


async def cmd_status(agent: WebTaskAgent) -> None:
    await agent.status.refresh_counts()
    print(agent.status.summary_text().replace("*", ""))


async def cmd_scan(agent: WebTaskAgent, url: str | None) -> None:
    await agent.start_browser()
    try:
        tasks = await agent.scan(url)
        print(f"added {len(tasks)} tasks")
        for t in tasks:
            print(f"- {t.id} [{t.kind.value}] {t.title}")
    finally:
        await agent.stop_browser()


async def cmd_next(agent: WebTaskAgent, login_url: str | None) -> None:
    await agent.start_browser()
    try:
        if login_url:
            await agent.ensure_session(login_url)
        task = await agent.process_one()
        if not task:
            print("queue empty")
            return
        print(f"{task.id} -> {task.status.value}: {task.result_note}")
    finally:
        await agent.stop_browser()


async def cmd_add(agent: WebTaskAgent, title: str, url: str, desc: str) -> None:
    task = await agent.add_task(
        Task(title=title, url=url, description=desc, source="cli")
    )
    print(f"added {task.id} kind={task.kind.value} status={task.status.value}")


async def cmd_loop(agent: WebTaskAgent) -> None:
    await agent.run_loop()


def main() -> None:
    ensure_data_dirs()
    args = build_parser().parse_args()
    settings = get_settings()

    if args.cmd == "bot":
        from src.telegram_bot import TelegramBot

        if not settings.telegram_bot_token or not settings.telegram_allowed_user_id:
            print(
                "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_ALLOWED_USER_ID in .env",
                file=sys.stderr,
            )
            sys.exit(1)
        TelegramBot().run()
        return

    agent = WebTaskAgent()

    if args.cmd == "status":
        asyncio.run(cmd_status(agent))
    elif args.cmd == "scan":
        asyncio.run(cmd_scan(agent, args.url))
    elif args.cmd == "next":
        asyncio.run(cmd_next(agent, args.url_login))
    elif args.cmd == "add":
        asyncio.run(cmd_add(agent, args.title, args.url, args.desc))
    elif args.cmd == "loop":
        try:
            asyncio.run(cmd_loop(agent))
        except KeyboardInterrupt:
            print("bye")
    else:
        raise SystemExit(f"unknown command {args.cmd}")


if __name__ == "__main__":
    main()
