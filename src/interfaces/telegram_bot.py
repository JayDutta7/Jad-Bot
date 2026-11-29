"""Telegram Bot Bridge for Jad-Bot: Mobile channel integration using python-telegram-bot.

Hardened with:
- Strict user/chat allowlist authorization (`TELEGRAM_ALLOWED_USERS` and `TELEGRAM_CHAT_ID`)
- Async executor offloading for blocking agent/STT/DB work
- Clean async stop() lifecycle and secret redaction in logs
"""
import asyncio
import logging
import os
import tempfile
import threading
from typing import Any, List, Optional

from src.core.config import (
    TELEGRAM_ALLOWED_USERS,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    USER_TITLE,
    get_time_of_day_greeting,
)
from src.core.logging_config import redact_sensitive
from src.services.agent import get_agent
from src.services.tools.task_manager import add_task, get_calendar_events, list_tasks
from src.services.voice import get_voice

logger = logging.getLogger("JadBot.Telegram")


class TelegramBotBridge:
    """Manages the Telegram Bot polling lifecycle and outbound proactive notifications."""

    _instance: Optional["TelegramBotBridge"] = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(TelegramBotBridge, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        bot_controller=None,
        allowed_users: Optional[List[str]] = None,
    ):
        if getattr(self, "_initialized", False):
            if bot_controller is not None:
                self.bot_controller = bot_controller
            return

        self.token = (token if token is not None else TELEGRAM_BOT_TOKEN).strip()
        self.chat_id = str(chat_id if chat_id is not None else TELEGRAM_CHAT_ID).strip()
        self.allowed_users = [
            str(u).strip() for u in (allowed_users if allowed_users is not None else TELEGRAM_ALLOWED_USERS) if str(u).strip()
        ]
        self.bot_controller = bot_controller
        self.agent = get_agent()
        self.voice = get_voice()

        self._app = None
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_event = threading.Event()

        self._has_ptb = False
        try:
            import telegram  # type: ignore
            from telegram.ext import Application  # type: ignore  # noqa: F401
            self._has_ptb = True
        except ImportError:
            self._has_ptb = False

        if not self.is_configured():
            if not self._has_ptb:
                logger.info("[Telegram Bridge] 'python-telegram-bot' not installed. Running in desktop/CLI mode.")
            else:
                logger.info(
                    "[Telegram Bridge] TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing in .env. Mobile alerts disabled."
                )

        self._initialized = True

    @classmethod
    def reset_instance(cls) -> None:
        with cls._lock:
            if cls._instance is not None:
                cls._instance.stop()
            cls._instance = None

    def is_configured(self) -> bool:
        """Returns True only if PTB is installed and both token and chat_id are present."""
        return bool(self._has_ptb and self.token and self.chat_id)

    def is_authorized(self, user_id: Optional[str], chat_id: Optional[str] = None) -> bool:
        """Checks whether an incoming Telegram user/chat is permitted to interact with J.A.D."""
        uid = str(user_id or "").strip()
        cid = str(chat_id or "").strip()
        if self.allowed_users:
            return bool(uid and uid in self.allowed_users)
        if self.chat_id:
            return bool(cid and cid == str(self.chat_id))
        return False

    def _run_outbound_async(self, coro_factory) -> bool:
        """Runs a single outbound Telegram message coroutine cleanly."""
        if not self.is_configured():
            return False

        def _worker():
            try:
                asyncio.run(coro_factory())
            except Exception as exc:
                logger.warning("[Telegram Outbound Error]: %s", redact_sensitive(str(exc), [self.token]))

        t = threading.Thread(target=_worker, daemon=True, name="TelegramOutboundThread")
        t.start()
        return True

    def send_proactive_message(self, text: str, parse_mode: Optional[str] = None) -> bool:
        """Sends an automated proactive push message to the configured user Telegram chat."""
        if not self.is_configured():
            logger.debug("[Telegram Notice]: Proactive message skipped (not configured).")
            return False

        import telegram  # type: ignore

        async def _send():
            bot = telegram.Bot(token=self.token)
            await bot.send_message(chat_id=self.chat_id, text=text, parse_mode=parse_mode)

        return self._run_outbound_async(_send)

    def send_alarm_alert(self, title: str, text: str) -> bool:
        """Sends an alarm notification with interactive inline [Dismiss] and [Snooze 10m] buttons."""
        if not self.is_configured():
            return False

        import telegram  # type: ignore
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup  # type: ignore

        keyboard = [
            [
                InlineKeyboardButton("🔔 Dismiss Alarm", callback_data="alarm_dismiss"),
                InlineKeyboardButton("💤 Snooze 10m", callback_data="alarm_snooze_10"),
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        async def _send():
            bot = telegram.Bot(token=self.token)
            message_text = f"⏰ <b>{title}</b>\n\n{text}"
            await bot.send_message(
                chat_id=self.chat_id,
                text=message_text,
                reply_markup=reply_markup,
                parse_mode="HTML",
            )

        return self._run_outbound_async(_send)

    def _build_application(self):
        """Constructs python-telegram-bot application with authorized handlers."""
        from telegram import Update  # type: ignore
        from telegram.ext import (  # type: ignore
            ApplicationBuilder,
            CallbackQueryHandler,
            CommandHandler,
            ContextTypes,
            MessageHandler,
            filters,
        )

        app = ApplicationBuilder().token(self.token).build()

        async def _check_auth(update: Update) -> bool:
            uid = str(update.effective_user.id) if update.effective_user else ""
            cid = str(update.effective_chat.id) if update.effective_chat else ""
            if self.is_authorized(uid, cid):
                return True
            logger.warning("[Telegram Security] Blocked unauthorized access from user_id=%s chat_id=%s", uid, cid)
            if update.message:
                await update.message.reply_text("Unauthorized access.")
            elif update.callback_query:
                await update.callback_query.answer("Unauthorized.", show_alert=True)
            return False

        async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            greeting = get_time_of_day_greeting()
            msg = (
                f"👋 <b>{greeting} {USER_TITLE}!</b>\n\n"
                f"I am <b>Jad-Bot</b>, your personal life assistant.\n"
                "Here are some things I can do for you:\n"
                "• 📋 <code>/tasks</code> - View your current pending tasks\n"
                "• ➕ <code>/add &lt;task&gt;</code> - Add a new task\n"
                "• 📅 <code>/calendar</code> - Check today's schedule\n"
                "• 📊 <code>/status</code> - View bot status & next routine\n"
                "• 🌅 <code>/morning</code> - Run morning briefing right now\n"
                "• ☀️ <code>/midday</code> - Run midday check-in\n"
                "• 🌆 <code>/evening</code> - Run evening wrap-up\n"
                "• 🌙 <code>/winddown</code> - Run 10 PM reflection\n\n"
                "You can also send me <b>text messages</b> or <b>voice notes</b>!"
            )
            await update.message.reply_text(msg, parse_mode="HTML")

        async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
            await cmd_start(update, context)

        async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            if self.bot_controller:
                now = self.bot_controller.get_current_time()
                secs, target = self.bot_controller.get_seconds_until_next_alarm()
                h = int(secs // 3600)
                m = int((secs % 3600) // 60)
                time_str = target.strftime("%d/%m/%Y %I:%M %p")
                reply = (
                    f"🤖 <b>Jad-Bot Status</b>\n"
                    f"• Time (GMT+5:30): {now.strftime('%d/%m/%Y %I:%M:%S %p')}\n"
                    f"• Next Target: {time_str} (in {h}h {m}m)\n"
                    f"• Alarm Ringing: {self.bot_controller.alarm.is_ringing}\n"
                    f"• Sleep Lock: {self.bot_controller.sleep_preventer._is_active}\n"
                )
            else:
                reply = "🤖 Jad-Bot is online and operating in background."
            await update.message.reply_text(reply, parse_mode="HTML")

        async def cmd_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            result = await asyncio.to_thread(list_tasks, "pending")
            await update.message.reply_text(result)

        async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            text = " ".join(context.args) if context.args else ""
            if not text.strip():
                await update.message.reply_text("Please specify a task, e.g.: /add Review architecture docs")
                return
            result = await asyncio.to_thread(add_task, text, "medium", "today")
            await update.message.reply_text(result)

        async def cmd_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            events = await asyncio.to_thread(get_calendar_events, "today")
            await update.message.reply_text(events)

        async def cmd_morning(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            await update.message.reply_text("🌅 Triggering morning routine...")
            if self.bot_controller:
                threading.Thread(target=self.bot_controller.trigger_morning_routine, daemon=True).start()

        async def cmd_midday(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            await update.message.reply_text("☀️ Triggering midday check-in...")
            if self.bot_controller and hasattr(self.bot_controller, "trigger_midday_routine"):
                threading.Thread(target=self.bot_controller.trigger_midday_routine, daemon=True).start()

        async def cmd_evening(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            await update.message.reply_text("🌆 Triggering evening wrap-up...")
            if self.bot_controller and hasattr(self.bot_controller, "trigger_evening_routine"):
                threading.Thread(target=self.bot_controller.trigger_evening_routine, daemon=True).start()

        async def cmd_winddown(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            await update.message.reply_text("🌙 Triggering wind-down routine...")
            if self.bot_controller and hasattr(self.bot_controller, "trigger_winddown_routine"):
                threading.Thread(target=self.bot_controller.trigger_winddown_routine, daemon=True).start()

        async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            query = update.callback_query
            await query.answer()
            data = query.data

            if data == "alarm_dismiss":
                if self.bot_controller and hasattr(self.bot_controller, "dismiss_alarm"):
                    self.bot_controller.dismiss_alarm()
                elif self.bot_controller and hasattr(self.bot_controller, "alarm"):
                    self.bot_controller.alarm.stop_ringing()
                await query.edit_message_text(
                    text=f"✅ <b>Alarm Dismissed!</b>\nGood morning {USER_TITLE}! Have an awesome day.",
                    parse_mode="HTML",
                )
            elif data == "alarm_snooze_10":
                if self.bot_controller and hasattr(self.bot_controller, "snooze_alarm"):
                    self.bot_controller.snooze_alarm(minutes=10)
                elif self.bot_controller and hasattr(self.bot_controller, "alarm"):
                    self.bot_controller.alarm.stop_ringing()
                await query.edit_message_text(
                    text=f"💤 <b>Alarm Snoozed for 10 minutes.</b>\nI'll ring you again shortly, {USER_TITLE}.",
                    parse_mode="HTML",
                )

        async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            user_text = update.message.text if update.message else ""
            if not user_text:
                return
            reply = await asyncio.to_thread(self.agent.process_message, user_text[:2000], "telegram")
            await update.message.reply_text(reply)

        async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if not await _check_auth(update):
                return
            voice_file = await update.message.voice.get_file()
            fd, tmp_path = tempfile.mkstemp(suffix=".ogg", prefix="jad_tg_voice_")
            os.close(fd)

            try:
                await voice_file.download_to_drive(tmp_path)
                transcribed = await asyncio.to_thread(self.voice.transcribe_audio_file, tmp_path)
                if not transcribed:
                    await update.message.reply_text("🎙️ I could not transcribe that voice note.")
                    return

                await update.message.reply_text(f'🎙️ <i>Heard:</i> "{transcribed}"', parse_mode="HTML")
                reply = await asyncio.to_thread(self.agent.process_message, transcribed, "telegram_voice")
                await update.message.reply_text(reply)
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass

        app.add_handler(CommandHandler("start", cmd_start))
        app.add_handler(CommandHandler("help", cmd_help))
        app.add_handler(CommandHandler("status", cmd_status))
        app.add_handler(CommandHandler("tasks", cmd_tasks))
        app.add_handler(CommandHandler("add", cmd_add))
        app.add_handler(CommandHandler("calendar", cmd_calendar))
        app.add_handler(CommandHandler("morning", cmd_morning))
        app.add_handler(CommandHandler("midday", cmd_midday))
        app.add_handler(CommandHandler("evening", cmd_evening))
        app.add_handler(CommandHandler("winddown", cmd_winddown))
        app.add_handler(CallbackQueryHandler(handle_callback_query))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
        app.add_handler(MessageHandler(filters.VOICE, handle_voice))

        return app

    def start_polling_in_background(self) -> None:
        """Starts the Telegram bot polling in a dedicated background daemon thread."""
        if not self.is_configured():
            return

        if self._thread and self._thread.is_alive():
            logger.info("[Telegram] Bot polling is already active.")
            return

        self._stop_event.clear()

        def _run_bot():
            try:
                self._loop = asyncio.new_event_loop()
                asyncio.set_event_loop(self._loop)
                self._app = self._build_application()
                logger.info("[Telegram] Starting Telegram bot polling...")
                self._app.run_polling(stop_signals=None, close_loop=False)
            except Exception as exc:
                logger.warning("[Telegram Polling Notice]: %s", redact_sensitive(str(exc), [self.token]))

        self._thread = threading.Thread(target=_run_bot, daemon=True, name="TelegramBridgeThread")
        self._thread.start()
        logger.info("[Telegram] Bot bridge thread started.")

    def stop(self) -> None:
        """Stops the Telegram bot polling safely."""
        self._stop_event.set()
        if self._app and self._loop and self._loop.is_running():
            try:
                fut = asyncio.run_coroutine_threadsafe(self._app.stop(), self._loop)
                fut.result(timeout=3.0)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)


def get_telegram_bridge(bot_controller=None) -> TelegramBotBridge:
    """Returns singleton TelegramBotBridge instance."""
    return TelegramBotBridge(bot_controller=bot_controller)
