"""Unit tests for JadAgent and tool dispatch."""
import unittest

from src.services.agent import JadAgent


class TestJadAgent(unittest.TestCase):

    def setUp(self):
        self.agent = JadAgent()

    def test_execute_tool_call_add_task(self):
        result = self.agent.execute_tool_call(
            "add_task",
            {"title": "Automated Agent Test Task", "priority": "high", "due_date": "today"}
        )
        self.assertIn("✅", result)
        self.assertIn("Automated Agent Test Task", result)

    def test_execute_tool_call_list_tasks(self):
        result = self.agent.execute_tool_call("list_tasks", {"status": "pending"})
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 0)

    def test_process_message_offline_intent(self):
        reply = self.agent._offline_heuristic_reply("what are my tasks")
        self.assertIsInstance(reply, str)
        self.assertTrue("Tasks" in reply or "pending" in reply.lower())

    def test_unknown_tool_call(self):
        res = self.agent.execute_tool_call("non_existent_tool", {})
        self.assertIn("Error", res)


if __name__ == "__main__":
    unittest.main()
