"""Configuration settings for the Wake Up Bot."""
import os

# Root directory of the project
CORE_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(CORE_DIR)
BASE_DIR = os.path.dirname(SRC_DIR)

def _load_env_file():
    """Lightweight loader for .env file without external dependencies."""
    search_paths = [
        os.path.join(BASE_DIR, ".env"),
        os.path.join(SRC_DIR, ".env"),
    ]
    for env_path in search_paths:
        if os.path.exists(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            key, val = line.split("=", 1)
                            key = key.strip()
                            val = val.strip().strip("'\"")
                            if key not in os.environ:
                                os.environ[key] = val
            except Exception:
                pass

_load_env_file()

# Timezone: GMT +5:30 (India Standard Time)
TIMEZONE = "Asia/Kolkata"

# Alarm Target Times (24-hour format)
# Default Mon-Sat: 6:30 AM IST; Sunday: 7:00 AM IST
ALARM_HOUR = 6
ALARM_MINUTE = 30
SUNDAY_ALARM_HOUR = 7
SUNDAY_ALARM_MINUTE = 0

from datetime import datetime
from typing import Optional

# Persona & Response Configuration
USER_TITLE = "Boss"

def get_time_of_day(dt: Optional[datetime] = None) -> str:
    """
    Returns 'morning', 'noon', 'afternoon', 'evening', or 'night' based on local time:
    - 05:00 - 11:59: 'morning'
    - 12:00 - 12:59: 'noon'
    - 13:00 - 16:59: 'afternoon'
    - 17:00 - 18:59 (5 PM to 7 PM): 'evening'
    - 19:00 - 04:59 (7 PM to 5 AM): 'night'
    """
    if dt is None:
        try:
            from zoneinfo import ZoneInfo
            dt = datetime.now(ZoneInfo(TIMEZONE))
        except Exception:
            dt = datetime.now()
    hour = dt.hour
    if 5 <= hour < 12:
        return "morning"
    elif hour == 12:
        return "noon"
    elif 13 <= hour < 17:
        return "afternoon"
    elif 17 <= hour < 19:
        return "evening"
    else:
        return "night"


def get_time_of_day_greeting(dt: Optional[datetime] = None) -> str:
    """
    Returns 'Good morning', 'Good noon', 'Good afternoon', 'Good evening', or 'Good night' based on local time.
    """
    tod = get_time_of_day(dt)
    if tod == "morning":
        return "Good morning"
    elif tod == "noon":
        return "Good noon"
    elif tod == "afternoon":
        return "Good afternoon"
    elif tod == "evening":
        return "Good evening"
    else:
        return "Good night"


def get_greeting_response(dt: Optional[datetime] = None) -> str:
    """Dynamic greeting reply based on current local time."""
    tod = get_time_of_day(dt)
    return f"Hey {USER_TITLE}! Wishing you a great {tod}. How can I assist?"


def get_welcome_greeting(dt: Optional[datetime] = None) -> str:
    """Dynamic opening welcome greeting based on current local time."""
    return f"Hello, {USER_TITLE}"


GREETING_TRIGGER = "good morning"
GREETING_TRIGGERS = [
    "good morning", "morning",
    "good noon", "noon",
    "good afternoon", "afternoon",
    "good evening", "evening",
    "good night", "night",
    "hello", "hi", "hey"
]
GREETING_RESPONSE = f"Hey {USER_TITLE}! Wishing you a great day. How can I assist?"
WAKE_WORDS = [
    "hello jad", "hi jad", "wakeup jad", "wake up jad", "hey jad", "jad",
    "activate jad", "are you awake", "you awake", "wake up"
]
WAKE_RESPONSE = f"J.A.D. activated. How can I assist you, {USER_TITLE}?"
STANDBY_TIMEOUT_SECONDS = 15
STANDBY_MESSAGE = f"No command received. Going to standby now, {USER_TITLE}."

# [WAKE-SYSTEM] Wake up ONLY on commands like: "Hello, Jad", "Hi, Jad", "Wakeup, Jad", "Hey, Jad", "Jad"
WAKE_COMMANDS = [
    "hello jad",
    "hi jad",
    "wakeup jad",
    "wake up jad",
    "hey jad",
    "jad"
]
WAKE_PHRASE = "hello jad"
CLAP_WAKE_ENABLED = False  # Wake up is strictly command-only
CLAP_COUNT = 3
CLAP_THRESHOLD = 2000
CLAP_MIN_GAP = 0.15
CLAP_WINDOW = 2.0
INACTIVITY_TIMEOUT = 60


# Gemini API Configuration for Real-Time Grounded News Search
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = "gemini-3.6-flash"

# Fallback News Configuration (RSS feeds if Gemini API key is missing or offline)
MAX_NEWS_ITEMS = 5
NEWS_FEEDS = [
    "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en",
    "https://feeds.bbci.co.uk/news/world/rss.xml"
]

# Advanced Integrations
CRW_API_KEY = os.environ.get("CRW_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_ALLOWED_USERS = os.environ.get("TELEGRAM_ALLOWED_USERS", "").split(",") if os.environ.get("TELEGRAM_ALLOWED_USERS") else []

# Audio / Alarm settings
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
DATABASE_PATH = os.path.join(BASE_DIR, "data", "jad.db")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
EVENING_ROUTINE_HOUR = 21
ALARM_FILE = os.path.join(ASSETS_DIR, "alarm_sound.wav")
# Fallback to root alarm_sound.wav if assets not found
if not os.path.exists(ALARM_FILE) and os.path.exists(os.path.join(BASE_DIR, "alarm_sound.wav")):
    ALARM_FILE = os.path.join(BASE_DIR, "alarm_sound.wav")

MAX_ALARM_RING_SECONDS = 120  # Auto-timeout if no response after 2 minutes
