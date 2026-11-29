"""Automated tests for Alarm persistence across restarts, snooze, cancellation, and concurrency."""
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from src.audio.alarm import AlarmController
from src.core.bot import WakeUpBot
from src.core.config import TIMEZONE
from src.data.database import DatabaseManager


class TestAlarmPersistenceAndSnooze(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_alarm.db")
        DatabaseManager.reset_instances(self.db_path)

    def tearDown(self):
        DatabaseManager.reset_instances(self.db_path)
        self.temp_dir.cleanup()

    def test_custom_alarm_persists_across_restart(self):
        """Custom alarm settings saved on one WakeUpBot instance survive restart on a new instance."""
        bot1 = WakeUpBot(db_path=self.db_path)
        bot1.set_custom_alarm_time(7, 45)
        self.assertEqual(bot1.custom_alarm_hour, 7)
        self.assertEqual(bot1.custom_alarm_minute, 45)
        bot1.shutdown()

        # Simulate restart by clearing cached DB singleton and creating fresh WakeUpBot
        DatabaseManager.reset_instances(self.db_path)
        bot2 = WakeUpBot(db_path=self.db_path)
        self.assertEqual(bot2.custom_alarm_hour, 7)
        self.assertEqual(bot2.custom_alarm_minute, 45)

        h, m, desc = bot2.get_alarm_time_for_date(datetime(2026, 11, 30).date())
        self.assertEqual((h, m), (7, 45))
        self.assertIn("Custom Alarm", desc)

        # Reset and verify persistence of reset
        bot2.reset_custom_alarm_time()
        bot2.shutdown()
        DatabaseManager.reset_instances(self.db_path)
        bot3 = WakeUpBot(db_path=self.db_path)
        self.assertIsNone(bot3.custom_alarm_hour)
        self.assertIsNone(bot3.custom_alarm_minute)
        bot3.shutdown()

    def test_snooze_creation_persistence_and_cancellation(self):
        """Snooze sets future trigger persisted in DB and dismiss/cancel clears it cleanly."""
        bot = WakeUpBot(db_path=self.db_path)
        bot.alarm.stop_ringing = MagicMock()

        msg = bot.snooze_alarm(minutes=10)
        self.assertIn("10 minutes", msg)
        self.assertIsNotNone(bot.snooze_until)
        self.assertIsNotNone(bot._snooze_timer)

        settings = bot.db.get_alarm_settings()
        self.assertIsNotNone(settings["snooze_until"])

        # Cancel via dismiss_alarm
        dismiss_msg = bot.dismiss_alarm()
        self.assertIn("Alarm silenced", dismiss_msg)
        self.assertIsNone(bot.snooze_until)
        self.assertIsNone(bot._snooze_timer)
        self.assertIsNone(bot.db.get_alarm_settings()["snooze_until"])
        bot.shutdown()

    def test_snooze_validation_rejects_invalid_minutes(self):
        bot = WakeUpBot(db_path=self.db_path)
        with self.assertRaises(ValueError):
            bot.snooze_alarm(minutes=0)
        with self.assertRaises(ValueError):
            bot.snooze_alarm(minutes=500)
        with self.assertRaises(ValueError):
            bot.snooze_alarm(minutes=True)  # type: ignore[arg-type]
        bot.shutdown()

    def test_duplicate_alarm_execution_prevented(self):
        """_check_due_alarm fires once for target minute and rejects duplicates in same minute."""
        bot = WakeUpBot(db_path=self.db_path)
        tz = ZoneInfo(TIMEZONE)
        target = datetime(2026, 11, 29, 6, 30, 0, tzinfo=tz)
        with patch.object(bot, "get_current_time", return_value=target + timedelta(seconds=5)):
            self.assertTrue(bot._check_due_alarm(target))
            # Same minute must NOT fire again
            self.assertFalse(bot._check_due_alarm(target))
        bot.shutdown()

    def test_alarm_controller_prevents_concurrent_threads_and_stops_cleanly(self):
        """AlarmController prevents concurrent ringing threads and stops playback subprocess."""
        wav_path = os.path.join(self.temp_dir.name, "alarm_test.wav")
        ctrl = AlarmController(alarm_file=wav_path)
        self.assertTrue(os.path.exists(wav_path))

        with patch("src.audio.alarm.show_desktop_notification"), \
             patch.object(ctrl, "trigger_android_intent_alarm"), \
             patch.object(ctrl, "_ring_loop", side_effect=lambda: time.sleep(0.2)):
            first = ctrl.start_ringing()
            second = ctrl.start_ringing()
            self.assertTrue(first)
            self.assertFalse(second)  # Duplicate rejected
            ctrl.stop_ringing()
            self.assertFalse(ctrl.is_ringing)


if __name__ == "__main__":
    unittest.main()
