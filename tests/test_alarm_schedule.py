"""Unit tests for adaptive alarm schedule (6:30 AM weekdays / 7:00 AM Sunday) and dynamic time changes."""
import datetime
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.bot import WakeUpBot
from src.core.config import ALARM_HOUR, ALARM_MINUTE, SUNDAY_ALARM_HOUR, SUNDAY_ALARM_MINUTE


class TestAlarmSchedule(unittest.TestCase):

    def setUp(self):
        self.bot = WakeUpBot()

    def test_default_config_times(self):
        self.assertEqual(ALARM_HOUR, 6)
        self.assertEqual(ALARM_MINUTE, 30)
        self.assertEqual(SUNDAY_ALARM_HOUR, 7)
        self.assertEqual(SUNDAY_ALARM_MINUTE, 0)

    def test_weekday_schedule_evaluation(self):
        # 2026-09-23 is Wednesday (weekday 2)
        wednesday = datetime.date(2026, 9, 23)
        h, m, desc = self.bot.get_alarm_time_for_date(wednesday)
        self.assertEqual(h, 6)
        self.assertEqual(m, 30)
        self.assertIn("6:30 AM", desc)

    def test_sunday_schedule_evaluation(self):
        # 2026-09-27 is Sunday (weekday 6)
        sunday = datetime.date(2026, 9, 27)
        h, m, desc = self.bot.get_alarm_time_for_date(sunday)
        self.assertEqual(h, 7)
        self.assertEqual(m, 0)
        self.assertIn("Sunday", desc)
        self.assertIn("7:00 AM", desc)

    def test_custom_alarm_time_override(self):
        # Set custom alarm to 8:15 AM
        msg = self.bot.set_custom_alarm_time(8, 15)
        self.assertIn("8:15 AM", msg)

        # Check that both weekday and Sunday adopt custom time
        wednesday = datetime.date(2026, 9, 23)
        sunday = datetime.date(2026, 9, 27)
        h_wed, m_wed, desc_wed = self.bot.get_alarm_time_for_date(wednesday)
        h_sun, m_sun, desc_sun = self.bot.get_alarm_time_for_date(sunday)

        self.assertEqual(h_wed, 8)
        self.assertEqual(m_wed, 15)
        self.assertEqual(h_sun, 8)
        self.assertEqual(m_sun, 15)
        self.assertIn("Custom", desc_wed)

    def test_reset_custom_alarm_time(self):
        self.bot.set_custom_alarm_time(9, 0)
        self.assertIsNotNone(self.bot.custom_alarm_hour)

        reset_msg = self.bot.reset_custom_alarm_time()
        self.assertIn("default", reset_msg)
        self.assertIn("6:30 AM", reset_msg)
        self.assertIn("7:00 AM", reset_msg)
        self.assertIsNone(self.bot.custom_alarm_hour)
        self.assertIsNone(self.bot.custom_alarm_minute)

    def test_parse_alarm_time_commands(self):
        cases = [
            ("set alarm to 7:30 am", ("set", 7, 30)),
            ("change alarm to 8 am", ("set", 8, 0)),
            ("wake me up at 6.15 am", ("set", 6, 15)),
            ("set alarm for 7 am", ("set", 7, 0)),
            ("change wake up time to 8:30 pm", ("set", 20, 30)),
            ("reset alarm", ("reset", None, None)),
            ("default schedule", ("reset", None, None)),
        ]
        for text, expected in cases:
            res = self.bot.parse_alarm_time_command(text)
            self.assertEqual(res, expected, f"Failed on command: '{text}'")


if __name__ == "__main__":
    unittest.main()
