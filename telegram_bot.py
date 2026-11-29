"""Legacy standalone Telegram launcher with user allowlist & sanitized errors."""
import logging
import sys

from src.core.config import TELEGRAM_ALLOWED_USERS, TELEGRAM_BOT_TOKEN
from src.core.logging_config import setup_logging
from src.services.news import get_conversational_chat_reply

setup_logging(logging.INFO)
logger = logging.getLogger("JadBot.TelegramStandalone")


def _is_user_allowed(user_id: str) -> bool:
    if not TELEGRAM_ALLOWED_USERS:
        return False
    return str(user_id) in TELEGRAM_ALLOWED_USERS


if __name__ == "__main__":
    if not TELEGRAM_BOT_TOKEN:
        print("Error: TELEGRAM_BOT_TOKEN is not set in configuration.")
        sys.exit(1)

    try:
        from telegram import Update  # type: ignore
        from telegram.ext import ApplicationBuilder, ContextTypes, MessageHandler, filters  # type: ignore
    except ImportError:
        print("Error: python-telegram-bot is not installed.")
        sys.exit(1)

    async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = str(update.effective_user.id) if update.effective_user else ""
        if not _is_user_allowed(user_id):
            await update.message.reply_text("Unauthorized access.")
            return

        user_text = update.message.text or ""
        try:
            cleaned = user_text.lower()
            if "weather" in cleaned:
                from src.services.weather import get_current_weather
                weather_data = get_current_weather()
                reply = weather_data.get("spoken_text", "Weather not available.")
            elif "news" in cleaned:
                from src.services.news import get_morning_news_speech
                reply = get_morning_news_speech()
            else:
                reply = get_conversational_chat_reply(user_text)
            await update.message.reply_text(reply)
        except Exception as exc:
            logger.error("Error handling message: %s", exc)
            await update.message.reply_text("I encountered an unexpected error processing your request.")

    async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = str(update.effective_user.id) if update.effective_user else ""
        if not _is_user_allowed(user_id):
            await update.message.reply_text("Unauthorized access.")
            return
        await update.message.reply_text("Voice message received! Use src.interfaces.telegram_bot for full audio transcription.")

    application = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.add_handler(MessageHandler(filters.VOICE, handle_voice))

    print("Telegram Bot is running... Press Ctrl+C to stop.")
    application.run_polling()
