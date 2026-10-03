"""Telegram Bot Bridge for Jad-Bot: Mobile channel integration using python-telegram-bot.

Features:
- Automated proactive push notifications to a configured TELEGRAM_CHAT_ID.
- Interactive inline buttons for alarms ([Dismiss], [Snooze 10m]).
- Conversational command and text handling powered by JadAgent.
- Voice audio note handling (download .ogg -> Faster-Whisper transcription -> agent response).
- Graceful fallbacks when TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID are not provided.
"""
import asyncio
import logging
import os
import tempfile
import threading
from typing import Any, Callable, Optional

from src.core.config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, USER_TITLE, get_time_of_day_greeting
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
    ):
        if getattr(self, "_initialized", False):
            if bot_controller is not None:
                self.bot_controller = bot_controller
            return

        self.token = token or TELEGRAM_BOT_TOKEN
        self.chat_id = chat_id or TELEGRAM_CHAT_ID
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
            from telegram.ext import Application  # type: ignore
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

    def is_configured(self) -> bool:
        """Returns True only if PTB is installed and both token and chat_id are present."""
        return bool(self._has_ptb and self.token and self.chat_id)

    # ---------------- Proactive Outbound Messaging ----------------

    def send_proactive_message(self, text: str, parse_mode: Optional[str] = None) -> bool:
        """Sends an automated proactive push message to the configured user Telegram chat."""
        if not self.is_configured():
            logger.debug("[Telegram Notice]: Proactive message skipped (not configured): %s", text[:60])
            return False

        try:
            import telegram  # type: ignore

            async def _send():
                bot = telegram.Bot(token=self.token)
                await bot.send_message(
                    chat_id=self.chat_id,
                    text=text,
                    parse_mode=parse_mode
                )

            # Fire and forget / run in worker
            threading.Thread(target=lambda: asyncio.run(_send()), daemon=True).start()
            return True
        except Exception as e:
            logger.warning("[Telegram Proactive Send Error]: %s", e)
            return False

    def send_alarm_alert(self, title: str, text: str) -> bool:
        """Sends an alarm notification with interactive inline [Dismiss] and [Snooze 10m] buttons."""
        if not self.is_configured():
            return False

        try:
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
                    parse_mode="HTML"
                )

            threading.Thread(target=lambda: asyncio.run(_send()), daemon=True).start()
            return True
        except Exception as e:
            logger.warning("[Telegram Alarm Alert Error]: %s", e)
            return False

    # ---------------- Telegram Bot Application & Handlers ----------------

    def _build_application(self):
        """Constructs python-telegram-bot application with handlers."""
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

        # Command Handlers
        async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
            if self.bot_controller:
                now = self.bot_controller.get_current_time()
                secs, target = self.bot_controller.get_seconds_until_next_alarm()
                h = int(secs // 3600)
                m = int((secs % 3600) // 60)
                time_str = target.strftime('%d/%m/%Y %I:%M %p')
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
            result = list_tasks(status="pending")
            await update.message.reply_text(result)

        async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
            text = " ".join(context.args) if context.args else ""
            if not text:
                await update.message.reply_text("Please specify a task, e.g.: /add Review architecture docs")
                return
            result = add_task(title=text, priority="medium", due_date="today")
            await update.message.reply_text(result)

        async def cmd_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE):
            events = get_calendar_events(day="today")
            await update.message.reply_text(events)

        async def cmd_morning(update: Update, context: ContextTypes.DEFAULT_TYPE):
            await update.message.reply_text("🌅 Triggering morning routine...")
            if self.bot_controller:
                threading.Thread(target=self.bot_controller.trigger_morning_routine, daemon=True).start()

        async def cmd_midday(update: Update, context: ContextTypes.DEFAULT_TYPE):
            await update.message.reply_text("☀️ Triggering midday check-in...")
            if self.bot_controller:
                threading.Thread(target=self.bot_controller.trigger_midday_routine, daemon=True).start()

        async def cmd_evening(update: Update, context: ContextTypes.DEFAULT_TYPE):
            await update.message.reply_text("🌆 Triggering evening wrap-up...")
            if self.bot_controller:
                threading.Thread(target=self.bot_controller.trigger_evening_routine, daemon=True).start()

        async def cmd_winddown(update: Update, context: ContextTypes.DEFAULT_TYPE):
            await update.message.reply_text("🌙 Triggering wind-down routine...")
            if self.bot_controller:
                threading.Thread(target=self.bot_controller.trigger_winddown_routine, daemon=True).start()

        # Callback Query Handler for Inline Buttons ([Dismiss], [Snooze])
        async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
            query = update.callback_query
            await query.answer()
            data = query.data

            if data == "alarm_dismiss":
                if self.bot_controller and hasattr(self.bot_controller, "alarm"):
                    self.bot_controller.alarm.stop_ringing()
                await query.edit_message_text(
                    text=f"✅ <b>Alarm Dismissed!</b>\nGood morning {USER_TITLE}! Have an awesome day.",
                    parse_mode="HTML"
                )
            elif data == "alarm_snooze_10":
                if self.bot_controller and hasattr(self.bot_controller, "alarm"):
                    self.bot_controller.alarm.stop_ringing()
                    # Schedule snooze alarm 10 minutes from now
                    if hasattr(self.bot_controller, "snooze_alarm"):
                        self.bot_controller.snooze_alarm(minutes=10)
                await query.edit_message_text(
                    text=f"💤 <b>Alarm Snoozed for 10 minutes.</b>\nI'll ring you again shortly, {USER_TITLE}.",
                    parse_mode="HTML"
                )

        # Message Handlers (Text & Voice Notes)
        async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
            user_text = update.message.text
            if not user_text:
                return

            # Process with GenAI agent
            reply = self.agent.process_message(user_text, channel="telegram")
            await update.message.reply_text(reply)

        async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
            voice_file = await update.message.voice.get_file()
            with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp_ogg:
                tmp_path = tmp_ogg.name

            try:
                await voice_file.download_to_drive(tmp_path)
                # Transcribe with faster-whisper
                transcribed = self.voice.transcribe_audio_file(tmp_path)
                if not transcribed:
                    transcribed = "[Could not transcribe voice audio]"

                await update.message.reply_text(f"🎙️ <i>Heard:</i> \"{transcribed}\"", parse_mode="HTML")

                # Pass to agent
                reply = self.agent.process_message(transcribed, channel="telegram_voice")
                await update.message.reply_text(reply)
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)

        # Register handlers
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

    def start_polling_in_background(self):
        """Starts the Telegram bot polling in a dedicated background daemon thread."""
        if not self.is_configured():
            return

        if self._thread and self._thread.is_alive():
            logger.info("[Telegram] Bot polling is already active.")
            return

        def _run_bot():
            try:
                self._loop = asyncio.new_event_loop()
                asyncio.set_event_loop(self._loop)
                self._app = self._build_application()
                logger.info("[Telegram] Starting Telegram bot polling...")
                self._app.run_polling(stop_signals=None, close_loop=False)
            except Exception as e:
                logger.warning("[Telegram Polling Notice]: %s", e)

        self._thread = threading.Thread(target=_run_bot, daemon=True, name="TelegramBridgeThread")
        self._thread.start()
        logger.info("[Telegram] Bot bridge thread started.")

    def stop(self):
        """Stops the Telegram bot polling safely."""
        if self._app and self._loop and self._loop.is_running():
            try:
                self._loop.call_soon_threadsafe(self._app.stop)
            except Exception:
                pass


# Singleton accessor
def get_telegram_bridge(bot_controller=None) -> TelegramBotBridge:
    """Returns singleton TelegramBotBridge instance."""
    return TelegramBotBridge(bot_controller=bot_controller)
