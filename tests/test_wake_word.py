"""Unit tests for 'Hello Jad' Wake Word Activation."""
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.audio.voice import VoiceEngine
from src.core.bot import WakeUpBot
from src.core.config import WAKE_RESPONSE, WAKE_WORDS


class TestWakeWordActivation(unittest.TestCase):

    def setUp(self):
        from unittest.mock import MagicMock
        self.voice = VoiceEngine()
        self.voice.speak = MagicMock()
        self.bot = WakeUpBot()
        self.bot.voice.speak = MagicMock()

    def test_wake_words_config(self):
        self.assertIn("hello jad", WAKE_WORDS)
        self.assertIn("hey jad", WAKE_WORDS)
        self.assertIn("Boss", WAKE_RESPONSE)

    def test_voice_is_wake_word_positive(self):
        phrases = [
            "hello jad",
            "Hello Jad",
            "HELLO JAD",
            "hey jad",
            "hi jad",
            "jad",
            "hello jad what is the weather",
            "hey jad wake up",
            "jad turn off alarm",
        ]
        for phrase in phrases:
            self.assertTrue(self.voice.is_wake_word(phrase), f"Failed to detect wake word in: '{phrase}'")

    def test_voice_is_wake_word_negative(self):
        phrases = [
            "good morning",
            "latest news",
            "how are you",
            "set alarm to 7 am",
            "jaded feeling",
        ]
        for phrase in phrases:
            self.assertFalse(self.voice.is_wake_word(phrase), f"False positive wake word in: '{phrase}'")

    def test_bot_check_wake_word(self):
        reply = self.bot.check_wake_word("Hello Jad")
        self.assertIsNotNone(reply)
        self.assertIn("Boss", reply)
        self.assertIn("help you", reply.lower())

        no_reply = self.bot.check_wake_word("random chat message")
        self.assertIsNone(no_reply)

    def test_extract_wake_command(self):
        is_wake, cmd = self.voice.extract_wake_command("Hello Jad what is the weather today")
        self.assertTrue(is_wake)
        self.assertEqual(cmd, "what is the weather today")

        is_wake, cmd = self.voice.extract_wake_command("hey jad turn off alarm")
        self.assertTrue(is_wake)
        self.assertEqual(cmd, "turn off alarm")

        is_wake, cmd = self.voice.extract_wake_command("Hello Jad")
        self.assertTrue(is_wake)
        self.assertEqual(cmd, "")

        is_wake, cmd = self.voice.extract_wake_command("just a regular question")
        self.assertFalse(is_wake)
        self.assertEqual(cmd, "")

    def test_execute_voice_command(self):
        reply = self.bot.execute_voice_command("news")
        self.assertTrue(len(reply) > 0)

        agent_reply = self.bot.execute_voice_command("what are my tasks")
        self.assertTrue(len(agent_reply) > 0)


if __name__ == "__main__":
    unittest.main()
