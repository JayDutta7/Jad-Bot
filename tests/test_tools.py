"""Unit tests for Agent Callable Tools (task_manager.py)."""
import unittest

from src.services.tools.task_manager import (
    AGENT_TOOL_SCHEMAS,
    AGENT_TOOLS,
    add_task,
    complete_task,
    get_calendar_events,
    list_tasks,
    log_note_or_reflection,
)


class TestAgentTools(unittest.TestCase):

    def test_tool_schemas_defined(self):
        self.assertEqual(len(AGENT_TOOL_SCHEMAS), 4)
        names = [s["name"] for s in AGENT_TOOL_SCHEMAS]
        self.assertIn("add_task", names)
        self.assertIn("list_tasks", names)
        self.assertIn("get_calendar_events", names)
        self.assertIn("log_note_or_reflection", names)

    def test_add_task_validation(self):
        res = add_task(title="", priority="high")
        self.assertIn("Error", res)

        res_ok = add_task(title="Deploy Jad-Bot", priority="high", due_date="today")
        self.assertIn("✅", res_ok)
        self.assertIn("Deploy Jad-Bot", res_ok)

    def test_list_tasks(self):
        output = list_tasks(status="pending")
        self.assertIsInstance(output, str)
        self.assertTrue("Tasks" in output or "no pending tasks" in output.lower())

    def test_get_calendar_events(self):
        events = get_calendar_events(day="today")
        self.assertIsInstance(events, str)
        self.assertTrue("Scheduled" in events or "No calendar events" in events)

    def test_log_note_or_reflection(self):
        res = log_note_or_reflection("Today was very productive!")
        self.assertIn("📝", res)
        self.assertIn("Today was very productive", res)


if __name__ == "__main__":
    unittest.main()
