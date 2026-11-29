"""Unit tests for MultiPhaseScheduler: 4 daily scheduled routines and time calculations."""
import unittest
from datetime import datetime, date

from src.core.config import (
    EVENING_ROUTINE_HOUR,
    EVENING_ROUTINE_MINUTE,
    MIDDAY_ROUTINE_HOUR,
    MIDDAY_ROUTINE_MINUTE,
    MORNING_ROUTINE_HOUR,
    MORNING_ROUTINE_MINUTE,
    WINDDOWN_ROUTINE_HOUR,
    WINDDOWN_ROUTINE_MINUTE,
)
from src.core.scheduler import MultiPhaseScheduler


class TestMultiPhaseScheduler(unittest.TestCase):

    def setUp(self):
        self.scheduler = MultiPhaseScheduler()

    def test_configured_routine_times(self):
        self.assertEqual(MORNING_ROUTINE_HOUR, 6)
        self.assertEqual(MORNING_ROUTINE_MINUTE, 0)

        self.assertEqual(MIDDAY_ROUTINE_HOUR, 13)
        self.assertEqual(MIDDAY_ROUTINE_MINUTE, 0)

        self.assertEqual(EVENING_ROUTINE_HOUR, 18)
        self.assertEqual(EVENING_ROUTINE_MINUTE, 30)

        self.assertEqual(WINDDOWN_ROUTINE_HOUR, 22)
        self.assertEqual(WINDDOWN_ROUTINE_MINUTE, 0)

    def test_routine_times_count(self):
        today = date(2026, 9, 30)
        routines = self.scheduler.get_all_routine_times_for_date(today)
        self.assertEqual(len(routines), 4)

    def test_get_next_routine_info(self):
        name, target, delta = self.scheduler.get_next_routine_info()
        self.assertIsInstance(name, str)
        self.assertIsInstance(target, datetime)
        self.assertGreater(delta, 0)


if __name__ == "__main__":
    unittest.main()
