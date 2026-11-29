"""Unit tests for Weather Service and Welcome Greeting."""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.services.weather import (
    fetch_weather_openmeteo,
    format_weather_speech,
    get_current_weather,
)
from src.core.config import get_welcome_greeting
from src.core.bot import WakeUpBot


class TestWeatherService(unittest.TestCase):

    def test_format_weather_speech_rain_advice(self):
        sample_data = {
            "location": "Kolkata",
            "country": "India",
            "temp_c": "24",
            "feels_like_c": "24",
            "condition": "Light Rain",
            "humidity": "85",
            "wind_kmph": "15",
        }
        speech = format_weather_speech(sample_data)
        self.assertIn("Boss", speech)
        self.assertIn("light rain", speech.lower())
        self.assertIn("umbrella", speech.lower())

    def test_format_weather_speech_hot_advice(self):
        sample_data = {
            "location": "Delhi",
            "country": "India",
            "temp_c": "36",
            "feels_like_c": "38",
            "condition": "Sunny",
            "humidity": "30",
            "wind_kmph": "10",
        }
        speech = format_weather_speech(sample_data)
        self.assertIn("Boss", speech)
        self.assertIn("hydrated", speech.lower())

    @patch("src.services.weather.fetch_weather_wttr")
    def test_get_current_weather_success(self, mock_wttr):
        mock_wttr.return_value = {
            "location": "Kolkata",
            "country": "India",
            "temp_c": "29",
            "feels_like_c": "30",
            "condition": "Partly cloudy",
            "humidity": "70",
            "wind_kmph": "14",
            "source": "wttr.in",
        }
        report = get_current_weather("Kolkata")
        self.assertIsNotNone(report)
        self.assertEqual(report["location"], "Kolkata")
        self.assertEqual(report["temp_c"], "29")
        self.assertIn("spoken_text", report)
        self.assertIn("partly cloudy", report["spoken_text"].lower())

    def test_bot_welcome_greeting_text(self):
        bot = WakeUpBot()
        expected = get_welcome_greeting(bot.get_current_time())
        # Mock speak method so it does not invoke audio hardware during test
        with patch.object(bot.voice, "speak") as mock_speak:
            greeting = bot.speak_welcome_greeting(blocking=False)
            self.assertEqual(greeting, expected)
            mock_speak.assert_called_once_with(expected, blocking=False)


if __name__ == "__main__":
    unittest.main()
