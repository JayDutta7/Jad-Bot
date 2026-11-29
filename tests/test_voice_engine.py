"""Unit tests for VoiceEngine and voice recognition lifecycle."""
import os
import sys
import unittest
from unittest.mock import MagicMock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.audio.voice import VoiceEngine
from src.core.bot import WakeUpBot
from src.services.agent import JadAgent


class TestVoiceEngineRecognition(unittest.TestCase):

    def setUp(self):
        self.voice = VoiceEngine()
        self.voice.speak = MagicMock()
        self.bot = WakeUpBot()
        self.bot.voice.speak = MagicMock()

    def test_extract_wake_command_direct_prompts(self):
        """Test extracting combined wake-word and command in a single utterance."""
        cases = [
            ("hello jad what is the weather today", True, "what is the weather today"),
            ("hey jad turn off alarm", True, "turn off alarm"),
            ("Hello J.A.D., read top headlines", True, "read top headlines"),
            ("jad set alarm for 7:30 am", True, "set alarm for 7:30 am"),
            ("wake up jad what is my schedule", True, "what is my schedule"),
            ("wake up", True, ""),
            ("hello jad", True, ""),
            ("jad", True, ""),
            ("good morning everyone", False, ""),
            ("check my to-do list", False, ""),
        ]
        for utterance, expected_wake, expected_cmd in cases:
            is_wake, cmd = self.voice.extract_wake_command(utterance)
            self.assertEqual(is_wake, expected_wake, f"Wake detection failed for: '{utterance}'")
            self.assertEqual(cmd, expected_cmd, f"Command extraction failed for: '{utterance}'")

    def test_custom_wake_commands_extraction(self):
        """Test extracting commands when custom wake words are learned."""
        self.voice.save_wake_commands(["computer", "wake up bot", "hey jarvis"])

        is_wake, cmd = self.voice.extract_wake_command("computer what is the time")
        self.assertTrue(is_wake)
        self.assertEqual(cmd, "what is the time")

        is_wake, cmd = self.voice.extract_wake_command("hey jarvis schedule meeting")
        self.assertTrue(is_wake)
        self.assertEqual(cmd, "schedule meeting")

        # Reset back to defaults
        self.voice.reset_wake_commands()

    def test_agent_generate_response_compatibility(self):
        """Ensure JadAgent provides generate_response alias without AttributeError."""
        agent = JadAgent()
        reply = agent.generate_response("what are my tasks")
        self.assertIsInstance(reply, str)
        self.assertTrue(len(reply) > 0)

    def test_bot_execute_voice_command(self):
        """Verify bot dispatches and returns voice commands cleanly."""
        res = self.bot.execute_voice_command("weather")
        self.assertIsInstance(res, str)
        self.assertTrue(len(res) > 0)

        res_news = self.bot.execute_voice_command("news")
        self.assertIsInstance(res_news, str)
        self.assertTrue(len(res_news) > 0)


if __name__ == "__main__":
    unittest.main()
