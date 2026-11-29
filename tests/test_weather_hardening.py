"""Automated tests for Weather Service: failures, honest offline mode, coordinate validation, and caching."""
import math
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from src.core.validation import SchemaValidationError
from src.services.weather import (
    clear_weather_cache,
    get_current_weather,
    set_active_location,
)


class TestWeatherHardening(unittest.TestCase):

    def setUp(self):
        clear_weather_cache()
        set_active_location("Kolkata", lat=22.5626, lon=88.3630, country="India", source="test")

    def tearDown(self):
        clear_weather_cache()

    def test_invalid_coordinates_rejected(self):
        """Out-of-bounds, NaN, Inf, partial, and boolean coordinates must raise SchemaValidationError."""
        invalid_pairs = [
            (91.0, 0.0),
            (-90.1, 10.0),
            (10.0, 180.5),
            (10.0, -181.0),
            (math.nan, 88.0),
            (22.5, math.inf),
            (True, 88.0),
            ("not_a_number", 88.0),
            (22.5, None),
            (None, 88.3),
        ]
        for lat, lon in invalid_pairs:
            with self.subTest(lat=lat, lon=lon):
                with self.assertRaises(SchemaValidationError):
                    get_current_weather(lat=lat, lon=lon)

    @patch("src.services.weather.fetch_weather_openmeteo", return_value=None)
    @patch("src.services.weather.fetch_weather_wttr", return_value=None)
    def test_offline_weather_never_fabricates_data(self, mock_wttr, mock_om):
        """When all weather APIs fail and cache is empty, return unavailable without hardcoded fake metrics."""
        report = get_current_weather("Kolkata")
        self.assertEqual(report["status"], "unavailable")
        self.assertEqual(report["data_status"], "unavailable")
        self.assertIsNone(report["temp_c"])
        self.assertIsNone(report["last_updated"])
        self.assertIn("unavailable", report["spoken_text"].lower())
        self.assertNotIn("26 degrees", report["spoken_text"].lower())

    @patch("src.services.weather.fetch_weather_openmeteo")
    @patch("src.services.weather.fetch_weather_wttr")
    def test_live_cache_and_stale_cache_fallback(self, mock_wttr, mock_om):
        """Caches live telemetry with last_updated and falls back to marked cached data when APIs fail."""
        mock_wttr.return_value = {
            "location": "Kolkata",
            "country": "India",
            "temp_c": "31",
            "feels_like_c": "34",
            "condition": "Clear",
            "humidity": "60",
            "wind_kmph": "11",
            "source": "wttr.in",
        }
        live_report = get_current_weather("Kolkata")
        self.assertEqual(live_report["data_status"], "live")
        self.assertIsNotNone(live_report["last_updated"])
        self.assertEqual(live_report["temp_c"], "31")

        # Force cache expiration while keeping entry in _WEATHER_CACHE, then simulate network outage
        from src.services import weather as weather_mod
        for entry in weather_mod._WEATHER_CACHE.values():
            entry["cached_at"] = 0

        mock_wttr.return_value = None
        mock_om.return_value = None
        cached_report = get_current_weather("Kolkata")
        self.assertEqual(cached_report["data_status"], "cached")
        self.assertEqual(cached_report["status"], "cached")
        self.assertEqual(cached_report["temp_c"], "31")
        self.assertIn("cached", cached_report["spoken_text"].lower())

    @patch("src.services.weather.fetch_weather_openmeteo")
    @patch("src.services.weather.fetch_weather_wttr")
    def test_zero_zero_coordinates_not_treated_as_missing(self, mock_wttr, mock_om):
        """Coordinates (0.0, 0.0) must be queried via coordinates rather than dropped by falsy checks."""
        mock_wttr.return_value = {
            "location": "Gulf of Guinea",
            "country": "",
            "temp_c": "27",
            "feels_like_c": "29",
            "condition": "Humid",
            "humidity": "82",
            "wind_kmph": "15",
            "source": "wttr.in",
        }
        report = get_current_weather(lat=0.0, lon=0.0)
        mock_wttr.assert_called_once_with(lat=0.0, lon=0.0)
        self.assertEqual(report["latitude"], 0.0)
        self.assertEqual(report["longitude"], 0.0)

    @patch("src.services.weather.urllib.request.urlopen")
    def test_api_timeout_handled_gracefully(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError("timed out")
        report = get_current_weather("Kolkata")
        self.assertEqual(report["data_status"], "unavailable")
        self.assertIsNone(report["temp_c"])


if __name__ == "__main__":
    unittest.main()
