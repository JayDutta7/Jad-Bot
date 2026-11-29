"""Unit tests for SQLite DatabaseManager."""
import os
import tempfile
import unittest

from src.data.database import DatabaseManager


class TestDatabaseManager(unittest.TestCase):

    def setUp(self):
        self.temp_db_file = tempfile.mktemp(suffix=".db")
        self.db = DatabaseManager(db_path=self.temp_db_file)

    def tearDown(self):
        if os.path.exists(self.temp_db_file):
            try:
                os.remove(self.temp_db_file)
            except Exception:
                pass

    def test_add_and_list_tasks(self):
        task = self.db.add_task(title="Write unit test", priority="high", due_date="today")
        self.assertIn("id", task)
        self.assertEqual(task["title"], "Write unit test")
        self.assertEqual(task["priority"], "high")

        pending = self.db.list_tasks(status="pending")
        self.assertTrue(any(t["id"] == task["id"] for t in pending))

    def test_complete_task(self):
        task = self.db.add_task(title="Task to complete", priority="medium")
        success = self.db.complete_task(task["id"])
        self.assertTrue(success)

        completed = self.db.list_tasks(status="completed")
        self.assertTrue(any(t["id"] == task["id"] for t in completed))

    def test_calendar_events(self):
        event = self.db.add_calendar_event(
            title="Team Sync",
            day="today",
            start_time="11:00 AM",
            end_time="11:30 AM",
            description="Sprint review"
        )
        self.assertEqual(event["title"], "Team Sync")

        events = self.db.get_calendar_events(day="today")
        self.assertTrue(any(e["title"] == "Team Sync" for e in events))

    def test_log_note_or_reflection(self):
        note = self.db.log_note_or_reflection("Learned about APScheduler", category="reflection")
        self.assertEqual(note["content"], "Learned about APScheduler")

        recent = self.db.get_recent_reflections(limit=5)
        self.assertTrue(any("APScheduler" in r["content"] for r in recent))

    def test_user_facts(self):
        self.db.set_user_fact(key="favorite_drink", value="Green Tea", category="preferences")
        facts = self.db.get_user_facts(category="preferences")
        self.assertTrue(any(f["key"] == "favorite_drink" and f["value"] == "Green Tea" for f in facts))


if __name__ == "__main__":
    unittest.main()
