"""Unit tests for Persistent Context & User Memory System."""
import unittest

from src.core.config import USER_TITLE
from src.core.memory import MemoryManager


class TestMemoryManager(unittest.TestCase):

    def setUp(self):
        self.memory = MemoryManager()

    def test_default_facts_seeded(self):
        facts = self.memory.get_all_facts()
        self.assertGreater(len(facts), 0)

        summary = self.memory.get_facts_summary()
        self.assertIn(USER_TITLE, summary)

    def test_save_and_retrieve_fact(self):
        self.memory.save_fact(key="project_focus", value="Jad-Bot Life Assistant", category="work")
        summary = self.memory.get_facts_summary()
        self.assertIn("Project Focus", summary)
        self.assertIn("Jad-Bot Life Assistant", summary)

    def test_build_system_prompt_injection(self):
        prompt = self.memory.build_system_prompt()
        self.assertIn("PERSISTENT USER MEMORY", prompt)
        self.assertIn("TOOL EXECUTION CAPABILITIES", prompt)
        self.assertIn("add_task", prompt)
        self.assertIn("list_tasks", prompt)


if __name__ == "__main__":
    unittest.main()
