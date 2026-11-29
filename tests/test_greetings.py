"""Unit tests verifying dynamic time-of-day greeting logic for morning, noon, afternoon, and evening."""
import datetime
import os
import sys
import unittest
from zoneinfo import ZoneInfo

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.config import (
    GREETING_TRIGGERS,
    TIMEZONE,
    get_greeting_response,
    get_time_of_day,
    get_time_of_day_greeting,
    get_welcome_greeting,
)
from src.services.news import format_rss_news_for_speech


class TestTimeOfDayGreetings(unittest.TestCase):

    def test_morning_range(self):
        tz = ZoneInfo(TIMEZONE)
        # 5:00 AM, 8:30 AM, 11:59 AM
        for h, m in [(5, 0), (8, 30), (11, 59)]:
            dt = datetime.datetime(2026, 9, 24, h, m, tzinfo=tz)
            self.assertEqual(get_time_of_day(dt), "morning", f"Failed at {h}:{m}")
            self.assertEqual(get_time_of_day_greeting(dt), "Good morning", f"Failed at {h}:{m}")
            self.assertIn("Good morning", get_greeting_response(dt))
            self.assertIn("Good morning", get_welcome_greeting(dt))

    def test_noon_range(self):
        tz = ZoneInfo(TIMEZONE)
        # 12:00 PM, 12:30 PM, 12:59 PM
        for h, m in [(12, 0), (12, 30), (12, 59)]:
            dt = datetime.datetime(2026, 9, 24, h, m, tzinfo=tz)
            self.assertEqual(get_time_of_day(dt), "noon", f"Failed at {h}:{m}")
            self.assertEqual(get_time_of_day_greeting(dt), "Good noon", f"Failed at {h}:{m}")
            self.assertIn("Good noon", get_greeting_response(dt))
            self.assertIn("Good noon", get_welcome_greeting(dt))

    def test_afternoon_range(self):
        tz = ZoneInfo(TIMEZONE)
        # 1:00 PM (13), 3:15 PM (15), 4:59 PM (16:59)
        for h, m in [(13, 0), (15, 15), (16, 59)]:
            dt = datetime.datetime(2026, 9, 24, h, m, tzinfo=tz)
            self.assertEqual(get_time_of_day(dt), "afternoon", f"Failed at {h}:{m}")
            self.assertEqual(get_time_of_day_greeting(dt), "Good afternoon", f"Failed at {h}:{m}")
            self.assertIn("Good afternoon", get_greeting_response(dt))
            self.assertIn("Good afternoon", get_welcome_greeting(dt))

    def test_evening_range(self):
        tz = ZoneInfo(TIMEZONE)
        # 5:00 PM (17), 6:00 PM (18), 6:59 PM (18:59) -> evening
        for h, m in [(17, 0), (18, 0), (18, 59)]:
            dt = datetime.datetime(2026, 9, 24, h, m, tzinfo=tz)
            self.assertEqual(get_time_of_day(dt), "evening", f"Failed at {h}:{m}")
            self.assertEqual(get_time_of_day_greeting(dt), "Good evening", f"Failed at {h}:{m}")
            self.assertIn("Good evening", get_greeting_response(dt))
            self.assertIn("Good evening", get_welcome_greeting(dt))

    def test_night_range(self):
        tz = ZoneInfo(TIMEZONE)
        # 7:00 PM (19), 8:00 PM (20), 11:59 PM (23:59), 00:15 AM (0), 4:30 AM (4) -> night
        for h, m in [(19, 0), (20, 0), (23, 59), (0, 15), (4, 30)]:
            dt = datetime.datetime(2026, 9, 24, h, m, tzinfo=tz)
            self.assertEqual(get_time_of_day(dt), "night", f"Failed at {h}:{m}")
            self.assertEqual(get_time_of_day_greeting(dt), "Good night", f"Failed at {h}:{m}")
            self.assertIn("Good night", get_greeting_response(dt))
            self.assertIn("Good night", get_welcome_greeting(dt))

    def test_greeting_triggers_comprehensiveness(self):
        expected_triggers = ["good morning", "morning", "good noon", "noon", "good afternoon", "afternoon", "good evening", "evening", "good night", "night", "hello", "hi"]
        for trig in expected_triggers:
            self.assertIn(trig, GREETING_TRIGGERS)

    def test_format_rss_news_includes_dynamic_greeting(self):
        headlines = ["Tech companies advance AI tools.", "Weather remains pleasant."]
        speech = format_rss_news_for_speech(headlines)
        current_greeting = get_time_of_day_greeting()
        self.assertTrue(speech.startswith(current_greeting))
        self.assertIn(get_time_of_day(), speech)


if __name__ == "__main__":
    unittest.main()
