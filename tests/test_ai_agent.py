"""Unit tests for Gemini Search Agent (src/services/ai_agent.py)."""
import unittest

from src.services.ai_agent import GeminiSearchAgent, ask_grounded_gemini


class TestGeminiSearchAgent(unittest.TestCase):

    def setUp(self):
        self.agent = GeminiSearchAgent()

    def test_agent_initialization(self):
        self.assertIsNotNone(self.agent)
        self.assertIn("gemini", self.agent.model)

    def test_empty_prompt_handling(self):
        res = self.agent.ask("   ")
        self.assertEqual(res["status"], "ok")
        self.assertIn("Boss", res["reply"])
        self.assertEqual(res["grounding_chunks"], [])

    def test_task_action_intent(self):
        res = self.agent.ask("what are my tasks")
        self.assertEqual(res["status"], "ok")
        self.assertTrue("Tasks" in res["reply"] or "pending" in res["reply"].lower())
        self.assertIsInstance(res["spoken_reply"], str)

    def test_calendar_intent(self):
        res = self.agent.ask("what is on my calendar for today")
        self.assertEqual(res["status"], "ok")
        self.assertTrue("Calendar" in res["reply"] or "Scheduled" in res["reply"])

    def test_offline_fallback_response_format(self):
        res = self.agent._offline_fallback_reply("Tell me something interesting")
        self.assertEqual(res["status"], "ok")
        self.assertIn("reply", res)
        self.assertIn("spoken_reply", res)
        self.assertIn("grounding_chunks", res)
        self.assertIsInstance(res["grounding_chunks"], list)

    def test_ask_grounded_gemini_wrapper(self):
        res = ask_grounded_gemini("add task: test search agent")
        self.assertEqual(res["status"], "ok")
        self.assertIn("added", res["reply"].lower())


if __name__ == "__main__":
    unittest.main()
