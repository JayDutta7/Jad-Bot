import os
import sys
import logging
import asyncio
from telegram import Update
from telegram.ext import ApplicationBuilder, ContextTypes, MessageHandler, filters
from src.core.config import TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_USERS
from src.core.bot import WakeUpBot
from src.services.news import get_conversational_chat_reply

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

bot_instance = WakeUpBot()

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if TELEGRAM_ALLOWED_USERS and user_id not in TELEGRAM_ALLOWED_USERS:
        await update.message.reply_text("Unauthorized access.")
        return

    user_text = update.message.text
    # Route input message into the central bot brain or LLM
    try:
        # Simple routing for now - if it's a wake word or simple query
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
    except Exception as e:
        logging.error(f"Error handling message: {e}")
        await update.message.reply_text(f"I encountered an error: {str(e)}")

async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if TELEGRAM_ALLOWED_USERS and user_id not in TELEGRAM_ALLOWED_USERS:
        await update.message.reply_text("Unauthorized access.")
        return

    # In a real implementation, we would download the voice note using get_file()
    # and pass it to our VoiceEngine. For now, acknowledge receipt.
    file = await context.bot.get_file(update.message.voice.file_id)
    await update.message.reply_text("Voice message received! Audio processing is coming soon.")

if __name__ == '__main__':
    if not TELEGRAM_BOT_TOKEN:
        print("Error: TELEGRAM_BOT_TOKEN is not set in configuration.")
        sys.exit(1)
        
    application = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.add_handler(MessageHandler(filters.VOICE, handle_voice))
    
    print("Telegram Bot is running... Press Ctrl+C to stop.")
    application.run_polling()
