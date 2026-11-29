"""Unit tests for Telegram Bot Bridge authorization and unconfigured handling."""
import unittest

from src.interfaces.telegram_bot import TelegramBotBridge


class TestTelegramBridge(unittest.TestCase):

    def setUp(self):
        TelegramBotBridge.reset_instance()

    def tearDown(self):
        TelegramBotBridge.reset_instance()

    def test_unconfigured_bridge_graceful_handling(self):
        bridge = TelegramBotBridge(token="", chat_id="")
        self.assertFalse(bridge.is_configured())
        self.assertFalse(bridge.send_proactive_message("Test message"))
        self.assertFalse(bridge.send_alarm_alert("Test Alarm", "Wake up!"))

    def test_telegram_allowlist_authorization(self):
        bridge = TelegramBotBridge(
            token="fake-token",
            chat_id="123456",
            allowed_users=["111111", "222222"],
        )
        self.assertTrue(bridge.is_authorized(user_id="111111", chat_id="999999"))
        self.assertFalse(bridge.is_authorized(user_id="999999", chat_id="123456"))
        self.assertFalse(bridge.is_authorized(user_id="", chat_id=""))

    def test_telegram_chat_id_fallback_authorization(self):
        bridge = TelegramBotBridge(token="fake-token", chat_id="123456", allowed_users=[])
        self.assertTrue(bridge.is_authorized(user_id="999999", chat_id="123456"))
        self.assertFalse(bridge.is_authorized(user_id="999999", chat_id="000000"))


if __name__ == "__main__":
    unittest.main()
