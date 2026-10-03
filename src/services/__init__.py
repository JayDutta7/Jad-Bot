"""Services and external integrations package."""
from .news import (
    clean_tts_text,
    fetch_news_via_gemini,
    fetch_news_via_rss,
    format_rss_news_for_speech,
    get_conversational_chat_reply,
    get_morning_news_speech,
)
from .weather import (
    get_active_location,
    get_current_weather,
    search_place_coordinates,
    set_active_location,
)

__all__ = [
    "clean_tts_text",
    "fetch_news_via_gemini",
    "fetch_news_via_rss",
    "format_rss_news_for_speech",
    "get_conversational_chat_reply",
    "get_morning_news_speech",
    "get_current_weather",
    "search_place_coordinates",
    "set_active_location",
    "get_active_location",
]

# Lazy exports for the new services
try:
    from .reminders import ReminderService
    __all__.append("ReminderService")
except ImportError:
    pass

try:
    from .memory import MemoryService
    __all__.append("MemoryService")
except ImportError:
    pass

try:
    from .search import SearchService
    __all__.append("SearchService")
except ImportError:
    pass

try:
    from .expenses import ExpenseService
    __all__.append("ExpenseService")
except ImportError:
    pass

try:
    from .calendar_service import CalendarService
    __all__.append("CalendarService")
except ImportError:
    pass

try:
    from .places import PlacesService
    __all__.append("PlacesService")
except ImportError:
    pass

try:
    from .rag import DocumentRAGService
    __all__.append("DocumentRAGService")
except ImportError:
    pass
