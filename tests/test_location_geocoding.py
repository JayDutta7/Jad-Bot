"""Unit tests for GPS Geolocation, Open-Meteo Geocoding, and Location tracking."""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.services.weather import (
    get_active_location,
    get_current_weather,
    search_place_coordinates,
    set_active_location,
)


class TestLocationGeocoding(unittest.TestCase):

    def test_set_and_get_active_location(self):
        set_active_location("Mumbai", lat=19.07, lon=72.87, country="India", source="test")
        loc = get_active_location()
        self.assertEqual(loc["place"], "Mumbai")
        self.assertAlmostEqual(loc["latitude"], 19.07, places=2)
        self.assertAlmostEqual(loc["longitude"], 72.87, places=2)
        self.assertEqual(loc["country"], "India")

    @patch("src.services.weather.urllib.request.urlopen")
    def test_search_place_coordinates_mock(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.read.return_value = (
            b'{"results": [{"name": "Kolkata", "latitude": 22.5626, "longitude": 88.363, "country": "India", "admin1": "West Bengal"}]}'
        )
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        res = search_place_coordinates("Kolkata")
        self.assertIsNotNone(res)
        self.assertEqual(res["place"], "Kolkata")
        self.assertAlmostEqual(res["latitude"], 22.56, places=1)
        self.assertAlmostEqual(res["longitude"], 88.36, places=1)
        self.assertEqual(res["country"], "India")

    def test_search_place_coordinates_with_prefixes(self):
        # Verify prefix sanitization in place searches
        with patch("src.services.weather.urllib.request.urlopen") as mock_urlopen:
            mock_response = MagicMock()
            mock_response.read.return_value = (
                b'{"results": [{"name": "Delhi", "latitude": 28.61, "longitude": 77.20, "country": "India", "admin1": "Delhi"}]}'
            )
            mock_response.__enter__.return_value = mock_response
            mock_urlopen.return_value = mock_response

            res = search_place_coordinates("I am in Delhi")
            self.assertIsNotNone(res)
            self.assertEqual(res["place"], "Delhi")


if __name__ == "__main__":
    unittest.main()
