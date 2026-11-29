import json
import unittest
from unittest.mock import patch, MagicMock

from src.core.config import USER_TITLE, WAKE_WORDS, WAKE_RESPONSE, STANDBY_TIMEOUT_SECONDS, STANDBY_MESSAGE
from src.core.bot import WakeUpBot
from src.audio.voice import VoiceEngine
from src.server.web import BotAPIServer, BotRequestHandler


class TestAwakeStandbyLogic(unittest.TestCase):
    def setUp(self):
        self.bot = WakeUpBot()
        self.voice = VoiceEngine()
        BotAPIServer.bot_instance = self.bot
        BotAPIServer.agent_state = "idle"

    def test_wake_words_and_response(self):
        """Test wake words include awake phrases and default response is correct."""
        self.assertTrue(self.voice.is_wake_word("are you awake"))
        self.assertTrue(self.voice.is_wake_word("wake up"))
        self.assertTrue(self.voice.is_wake_word("jad are you awake"))
        self.assertTrue(self.voice.is_wake_word("hello jad"))
        
        reply = self.bot.check_wake_word("are you awake")
        self.assertEqual(reply, f"Yes {USER_TITLE}, I am awake. How may I help you?")

    def test_standby_config(self):
        """Test standby timeout and announcement message are configured."""
        self.assertEqual(STANDBY_TIMEOUT_SECONDS, 15)
        self.assertIn("standby", STANDBY_MESSAGE.lower())
        self.assertIn(USER_TITLE, STANDBY_MESSAGE)

    def test_standby_endpoint(self):
        """Test /api/standby announces transition to standby and updates server state."""
        handler = object.__new__(BotRequestHandler)
        handler._send_json_response = MagicMock()
        
        with patch.object(self.bot.voice, 'speak'):
            handler._handle_standby()

        handler._send_json_response.assert_called_once()
        args = handler._send_json_response.call_args[0][0]
        self.assertEqual(args["status"], "standby")
        self.assertIn("No command received", args["message"])
        self.assertEqual(args["agent_state"], "idle")
        self.assertEqual(BotAPIServer.agent_state, "idle")
        self.assertIn("No command received", BotAPIServer.last_spoken_message)

    def test_chat_wake_word_enters_listening_state(self):
        """Test sending a wake phrase to /api/chat flags is_wake and awaits command for 15s."""
        handler = object.__new__(BotRequestHandler)
        handler._send_json_response = MagicMock()

        with patch.object(self.bot.voice, 'speak'):
            handler._handle_chat({"message": "are you awake"})

        handler._send_json_response.assert_called_once()
        args = handler._send_json_response.call_args[0][0]
        self.assertTrue(args.get("is_wake"))
        self.assertEqual(args.get("await_command_seconds"), 15)
        self.assertIn("awake", args.get("reply").lower())
        # Server stays in listening state (not idle)
        self.assertEqual(BotAPIServer.agent_state, "listening")


if __name__ == "__main__":
    unittest.main()
