"""Telegram control plane for the agent."""

from __future__ import annotations

import asyncio
from pathlib import Path

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .agent import WebTaskAgent
from .config import get_settings
from .logger import setup_logger
from .models import Task

log = setup_logger("telegram")


class TelegramBot:
    def __init__(self, agent: WebTaskAgent | None = None) -> None:
        self.settings = get_settings()
        if not self.settings.telegram_bot_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is required")
        if not self.settings.telegram_allowed_user_id:
            raise RuntimeError("TELEGRAM_ALLOWED_USER_ID is required")

        self.agent = agent or WebTaskAgent(notify=self.notify)
        self.agent.status.notify = self.notify
        self._otp_future: asyncio.Future[str | None] | None = None
        self.app = (
            Application.builder()
            .token(self.settings.telegram_bot_token)
            .build()
        )
        self._register()
        self.agent.set_otp_provider(self._otp_provider)

    def _allowed(self, update: Update) -> bool:
        user = update.effective_user
        return bool(user and user.id == self.settings.telegram_allowed_user_id)

    async def notify(self, message: str, photo: str | None = None) -> None:
        chat_id = self.settings.notify_chat_id
        if not chat_id:
            return
        try:
            if photo and Path(photo).exists():
                await self.app.bot.send_photo(
                    chat_id=chat_id,
                    photo=open(photo, "rb"),
                    caption=message[:1024],
                    parse_mode=ParseMode.MARKDOWN,
                )
            else:
                await self.app.bot.send_message(
                    chat_id=chat_id,
                    text=message,
                    parse_mode=ParseMode.MARKDOWN,
                    disable_web_page_preview=True,
                )
        except Exception as exc:
            log.warning("notify failed: %s", exc)
            try:
                await self.app.bot.send_message(chat_id=chat_id, text=message)
            except Exception:
                pass

    async def _otp_provider(self, prompt: str) -> str | None:
        loop = asyncio.get_running_loop()
        self._otp_future = loop.create_future()
        await self.notify(prompt)
        try:
            return await asyncio.wait_for(self._otp_future, timeout=300)
        except asyncio.TimeoutError:
            return None
        finally:
            self._otp_future = None

    def _register(self) -> None:
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("help", self.cmd_help))
        self.app.add_handler(CommandHandler("status", self.cmd_status))
        self.app.add_handler(CommandHandler("run", self.cmd_run))
        self.app.add_handler(CommandHandler("stop", self.cmd_stop))
        self.app.add_handler(CommandHandler("scan", self.cmd_scan))
        self.app.add_handler(CommandHandler("login", self.cmd_login))
        self.app.add_handler(CommandHandler("otp", self.cmd_otp))
        self.app.add_handler(CommandHandler("add", self.cmd_add))
        self.app.add_handler(CommandHandler("tasks", self.cmd_tasks))
        self.app.add_handler(CommandHandler("next", self.cmd_next))
        self.app.add_handler(CommandHandler("approve", self.cmd_approve))
        self.app.add_handler(CommandHandler("skip", self.cmd_skip))
        self.app.add_handler(CommandHandler("session", self.cmd_session))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_text))

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            await update.message.reply_text("Unauthorized.")
            return
        await update.message.reply_text(
            "termux-airdrop-agent online.\nKetik /help untuk perintah."
        )

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        text = (
            "*Commands*\n"
            "/status — status agent\n"
            "/run — start loop auto\n"
            "/stop — stop loop\n"
            "/scan [url] — scan quest board\n"
            "/login [url] — login + simpan session\n"
            "/otp <code> — kirim OTP/2FA\n"
            "/add <title> | <url> — tambah task manual\n"
            "/tasks — list task terbaru\n"
            "/next — proses 1 task sekarang\n"
            "/approve <id> — izinkan task risky\n"
            "/skip <id> — skip task\n"
            "/session — cek session state\n"
        )
        await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        await self.agent.status.refresh_counts()
        await update.message.reply_text(
            self.agent.status.summary_text(), parse_mode=ParseMode.MARKDOWN
        )

    async def cmd_run(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        self.agent.start_background()
        await update.message.reply_text("Loop started.")

    async def cmd_stop(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        await update.message.reply_text("Stopping...")
        await self.agent.stop()
        await update.message.reply_text("Stopped.")

    async def cmd_scan(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        url = " ".join(context.args).strip() or None
        await update.message.reply_text("Scanning...")
        try:
            tasks = await self.agent.scan(url)
            await update.message.reply_text(f"Found/added {len(tasks)} tasks.")
        except Exception as exc:
            await update.message.reply_text(f"Scan failed: {exc}")

    async def cmd_login(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        url = " ".join(context.args).strip() or None
        await update.message.reply_text("Login flow...")
        state = await self.agent.ensure_session(url)
        await update.message.reply_text(f"Session: {state.value}")

    async def cmd_otp(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        code = " ".join(context.args).strip()
        if not code:
            await update.message.reply_text("Usage: /otp 123456")
            return
        self.agent.submit_otp(code)
        if self._otp_future and not self._otp_future.done():
            self._otp_future.set_result(code)
        await update.message.reply_text("OTP submitted.")

    async def cmd_add(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        raw = " ".join(context.args).strip()
        if not raw:
            await update.message.reply_text("Usage: /add title | https://url")
            return
        if "|" in raw:
            title, url = [x.strip() for x in raw.split("|", 1)]
        else:
            title, url = raw, ""
        task = await self.agent.add_task(Task(title=title, url=url, source="telegram"))
        await update.message.reply_text(
            f"Added `{task.id}` kind={task.kind.value} status={task.status.value}",
            parse_mode=ParseMode.MARKDOWN,
        )

    async def cmd_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        tasks = await self.agent.db.list_tasks(limit=15)
        if not tasks:
            await update.message.reply_text("No tasks.")
            return
        lines = []
        for t in tasks:
            lines.append(f"`{t.id}` [{t.status.value}/{t.kind.value}] {t.title[:60]}")
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)

    async def cmd_next(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        await update.message.reply_text("Processing next task...")
        task = await self.agent.process_one()
        if not task:
            await update.message.reply_text("Queue empty.")
            return
        await update.message.reply_text(
            f"Done `{task.id}` -> {task.status.value}\n{task.result_note or ''}",
            parse_mode=ParseMode.MARKDOWN,
        )

    async def cmd_approve(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /approve <task_id>")
            return
        tid = context.args[0].strip()
        self.agent.approve_task(tid)
        await update.message.reply_text(f"Approved {tid}")

    async def cmd_skip(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /skip <task_id>")
            return
        tid = context.args[0].strip()
        task = await self.agent.skip_task(tid)
        if not task:
            await update.message.reply_text("Task not found")
            return
        await update.message.reply_text(f"Skipped {tid}")

    async def cmd_session(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        meta = self.agent.session.load_meta()
        await update.message.reply_text(
            f"state={self.agent.session.state.value}\nsaved={self.agent.session.has_saved_session()}\nmeta={meta}"
        )

    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._allowed(update):
            return
        text = (update.message.text or "").strip()
        # bare OTP if waiting
        if self._otp_future and not self._otp_future.done() and text.isdigit() and 4 <= len(text) <= 8:
            self.agent.submit_otp(text)
            self._otp_future.set_result(text)
            await update.message.reply_text("OTP submitted.")

    def run(self) -> None:
        log.info("starting telegram bot")
        self.app.run_polling(allowed_updates=Update.ALL_TYPES)
