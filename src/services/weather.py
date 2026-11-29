"""Weather Service: Fetches real-time weather telemetry with strict validation, caching, and honest offline states.
Zero external dependencies required (uses standard library urllib.request with wttr.in and Open-Meteo).
"""
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

try:
    from src.core.config import TIMEZONE, USER_TITLE
    from src.core.validation import SchemaValidationError, validate_coordinates
except ImportError:
    TIMEZONE = "Asia/Kolkata"
    USER_TITLE = "Boss"
    from src.core.validation import SchemaValidationError, validate_coordinates

logger = logging.getLogger("JadBot.Weather")

CACHE_TTL_SECONDS = 600  # 10 minutes
_STATE_LOCK = threading.RLock()

# Persistent active location state
ACTIVE_LOCATION: Dict[str, Any] = {
    "place": "Calcutta",
    "country": "India",
    "latitude": 22.5626,
    "longitude": 88.3630,
    "source": "default",
}

# In-memory cache keyed by normalized location/coordinates
_WEATHER_CACHE: Dict[str, Dict[str, Any]] = {}


def _clean_text(text: Any) -> str:
    """Removes extra whitespace and cleans weather condition strings."""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _now_iso() -> str:
    try:
        return datetime.now(ZoneInfo(TIMEZONE)).isoformat()
    except Exception:
        return datetime.now().isoformat()


def clear_weather_cache() -> None:
    """Clears cached weather entries safely (thread-safe)."""
    with _STATE_LOCK:
        _WEATHER_CACHE.clear()


def set_active_location(
    place: str,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    country: str = "",
    source: str = "manual",
) -> Dict[str, Any]:
    """Updates active location and validated coordinates, invalidating stale cache entries."""
    clean_place = _clean_text(place)
    if not clean_place:
        raise SchemaValidationError("Location name cannot be empty.")

    validated_lat = None
    validated_lon = None
    if lat is not None or lon is not None:
        if lat is None or lon is None:
            raise SchemaValidationError("Both latitude and longitude must be provided together.")
        validated_lat, validated_lon = validate_coordinates(lat, lon)

    with _STATE_LOCK:
        ACTIVE_LOCATION["place"] = clean_place
        if validated_lat is not None and validated_lon is not None:
            ACTIVE_LOCATION["latitude"] = validated_lat
            ACTIVE_LOCATION["longitude"] = validated_lon
        if country:
            ACTIVE_LOCATION["country"] = _clean_text(country)
        ACTIVE_LOCATION["source"] = source
        _WEATHER_CACHE.clear()
        return dict(ACTIVE_LOCATION)


def get_active_location() -> Dict[str, Any]:
    """Returns a copy of the current active location and coordinates."""
    with _STATE_LOCK:
        return dict(ACTIVE_LOCATION)


def search_place_coordinates(place_name: str) -> Optional[Dict[str, Any]]:
    """Searches for a place name via Open-Meteo Geocoding API and updates active location."""
    if not isinstance(place_name, str):
        return None
    clean = place_name.strip()
    if not clean:
        return None

    clean = re.sub(
        r"^(?:i(?:\s+am)?\s+(?:in|at|from)|currently\s+(?:in|at)|my\s+location\s+is\s+|(?:in|at|from))\s+",
        "",
        clean,
        flags=re.IGNORECASE,
    ).strip()
    clean = clean.strip(".!?,")[:120]
    if not clean:
        return None

    target = urllib.parse.quote(clean)
    url = f"https://geocoding-api.open-meteo.com/v1/search?name={target}&count=1&language=en&format=json"

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "JAD-Bot-Geocoding-Client/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as response:
            data = json.loads(response.read(262144).decode("utf-8"))
            results = data.get("results") if isinstance(data, dict) else None
            if isinstance(results, list) and results:
                top = results[0]
                if not isinstance(top, dict):
                    return None
                lat, lon = validate_coordinates(top.get("latitude"), top.get("longitude"))
                resolved_place = _clean_text(top.get("name") or clean)
                country = _clean_text(top.get("country") or "")
                admin1 = _clean_text(top.get("admin1") or "")

                display_parts = [p for p in (resolved_place, admin1, country) if p]
                info = {
                    "place": resolved_place,
                    "latitude": lat,
                    "longitude": lon,
                    "country": country,
                    "admin1": admin1,
                    "display_name": ", ".join(display_parts),
                    "source": "geocoded",
                }
                set_active_location(
                    place=resolved_place,
                    lat=lat,
                    lon=lon,
                    country=country,
                    source="geocoded",
                )
                return info
    except (urllib.error.URLError, TimeoutError, ValueError, SchemaValidationError) as exc:
        logger.warning("[Geocoding Error]: %s", exc)
    except Exception as exc:
        logger.warning("[Geocoding Unexpected Error]: %s", exc)

    return None


def fetch_weather_wttr(
    city: Optional[str] = None,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Fetches live weather data from wttr.in JSON endpoint with response validation."""
    if lat is not None and lon is not None:
        lat_f, lon_f = validate_coordinates(lat, lon)
        target = f"{lat_f:.4f},{lon_f:.4f}"
    elif city:
        target = urllib.parse.quote(_clean_text(city))
    else:
        return None

    url = f"https://wttr.in/{target}?format=j1"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "curl/7.88.1 (JAD-Bot-Weather-Client)",
            "Accept": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=6) as response:
            data = json.loads(response.read(524288).decode("utf-8"))
        if not isinstance(data, dict):
            return None

        current_list = data.get("current_condition")
        if not isinstance(current_list, list) or not current_list or not isinstance(current_list[0], dict):
            return None
        current = current_list[0]

        nearest_list = data.get("nearest_area")
        nearest = nearest_list[0] if isinstance(nearest_list, list) and nearest_list and isinstance(nearest_list[0], dict) else {}

        temp_c = current.get("temp_C")
        if temp_c is None:
            return None

        area_vals = nearest.get("areaName") or [{}]
        region_vals = nearest.get("region") or [{}]
        country_vals = nearest.get("country") or [{}]

        location_name = (
            city
            or (area_vals[0].get("value") if isinstance(area_vals, list) and area_vals else None)
            or (region_vals[0].get("value") if isinstance(region_vals, list) and region_vals else None)
            or "your area"
        )
        country = (
            country_vals[0].get("value")
            if isinstance(country_vals, list) and country_vals and isinstance(country_vals[0], dict)
            else ""
        )
        desc_vals = current.get("weatherDesc") or [{}]
        condition = (
            desc_vals[0].get("value")
            if isinstance(desc_vals, list) and desc_vals and isinstance(desc_vals[0], dict)
            else None
        ) or "Clear"

        return {
            "location": _clean_text(location_name),
            "country": _clean_text(country),
            "temp_c": str(temp_c),
            "feels_like_c": str(current.get("FeelsLikeC", temp_c)),
            "condition": _clean_text(condition),
            "humidity": str(current.get("humidity", "--")),
            "wind_kmph": str(current.get("windspeedKmph", "--")),
            "source": "wttr.in",
        }
    except Exception as exc:
        logger.debug("[Weather wttr.in Notice]: %s", exc)
        return None


def fetch_weather_openmeteo(
    lat: float,
    lon: float,
    city_name: Optional[str] = None,
    country_name: str = "",
) -> Optional[Dict[str, Any]]:
    """Fallback live weather fetcher using Open-Meteo free API with response validation."""
    try:
        lat_f, lon_f = validate_coordinates(lat, lon)
    except SchemaValidationError as exc:
        logger.warning("[Open-Meteo Coordinate Error]: %s", exc)
        return None

    url = (
        f"https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat_f:.4f}&longitude={lon_f:.4f}"
        "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m"
        "&current_weather=true"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "JAD-Bot-Weather-Client"})
        with urllib.request.urlopen(req, timeout=6) as response:
            data = json.loads(response.read(262144).decode("utf-8"))
        if not isinstance(data, dict):
            return None

        curr = data.get("current") if isinstance(data.get("current"), dict) else {}
        cw = data.get("current_weather") if isinstance(data.get("current_weather"), dict) else {}

        raw_temp = curr.get("temperature_2m", cw.get("temperature"))
        if raw_temp is None:
            return None

        temp_c = str(round(float(raw_temp)))
        raw_feels = curr.get("apparent_temperature", raw_temp)
        feels_c = str(round(float(raw_feels)))
        raw_wind = curr.get("wind_speed_10m", cw.get("windspeed"))
        wind_kmph = str(round(float(raw_wind))) if raw_wind is not None else "--"
        raw_hum = curr.get("relative_humidity_2m")
        humidity = str(round(float(raw_hum))) if raw_hum is not None else "--"
        code = int(curr.get("weather_code", cw.get("weathercode", 0)))

        code_map = {
            0: "Clear skies",
            1: "Mainly clear",
            2: "Partly cloudy",
            3: "Overcast",
            45: "Foggy",
            48: "Depositing rime fog",
            51: "Light drizzle",
            53: "Moderate drizzle",
            55: "Dense drizzle",
            61: "Slight rain",
            63: "Moderate rain",
            65: "Heavy rain",
            71: "Slight snow",
            80: "Rain showers",
            81: "Moderate rain showers",
            82: "Violent rain showers",
            95: "Thunderstorms",
        }
        condition = code_map.get(code, "Fair weather")

        return {
            "location": _clean_text(city_name or f"{lat_f:.2f}, {lon_f:.2f}"),
            "country": _clean_text(country_name),
            "temp_c": temp_c,
            "feels_like_c": feels_c,
            "condition": condition,
            "humidity": humidity,
            "wind_kmph": wind_kmph,
            "source": "Open-Meteo",
        }
    except Exception as exc:
        logger.debug("[Weather Open-Meteo Notice]: %s", exc)
        return None


def format_weather_speech(w: Dict[str, Any]) -> str:
    """Formats weather data into honest, natural spoken English for Boss."""
    status = w.get("data_status", "live")
    loc = w.get("location") or "your area"

    if status == "unavailable" or w.get("temp_c") is None:
        return (
            f"I'm sorry {USER_TITLE}, live weather telemetry for {loc} is currently unavailable "
            "because the meteorological services could not be reached."
        )

    temp = w.get("temp_c")
    cond = w.get("condition") or "clear conditions"
    hum = w.get("humidity", "--")
    feels = w.get("feels_like_c", temp)

    if status == "cached":
        last_upd = w.get("last_updated", "")
        time_hint = f" (last updated {last_upd[:16].replace('T', ' ')})" if last_upd else ""
        speech = f"Live weather servers are unreachable right now, {USER_TITLE}, so here is the last cached report for {loc}{time_hint}. "
    else:
        speech = f"Here is today's weather report, {USER_TITLE}. "

    speech += f"In {loc}, it is currently {temp} degrees Celsius with {str(cond).lower()}. "

    if feels is not None and str(feels) != str(temp) and str(feels) != "--":
        speech += f"It feels like {feels} degrees. "

    if hum and str(hum) != "--":
        speech += f"Humidity is at {hum} percent. "

    try:
        t_int = int(float(temp))
        c_lower = str(cond).lower()
        if any(k in c_lower for k in ("rain", "shower", "drizzle", "thunder")):
            speech += "Don't forget to take an umbrella with you today!"
        elif t_int >= 33:
            speech += "It's quite warm outside, so make sure to stay well hydrated today."
        elif t_int <= 14:
            speech += "It's a bit chilly, so keep a light jacket handy."
        else:
            speech += "It looks like great weather to have a productive day ahead!"
    except Exception:
        speech += "Have a wonderful and productive day ahead!"

    return speech.strip()


def get_current_weather(
    city: Optional[str] = None,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    persist_location: bool = False,
) -> Dict[str, Any]:
    """
    Fetches weather with strict coordinate validation, thread-safe caching,
    last_updated timestamp, and explicit live/cached/unavailable distinction.
    """
    if (lat is not None) != (lon is not None):
        raise SchemaValidationError("Both latitude and longitude must be provided together.")

    if lat is not None and lon is not None:
        use_lat, use_lon = validate_coordinates(lat, lon)
        if persist_location:
            if city:
                set_active_location(city, lat=use_lat, lon=use_lon, source="coords")
            else:
                with _STATE_LOCK:
                    ACTIVE_LOCATION["latitude"] = use_lat
                    ACTIVE_LOCATION["longitude"] = use_lon
                    ACTIVE_LOCATION["source"] = "coords"
    else:
        active = get_active_location()
        use_lat = active.get("latitude")
        use_lon = active.get("longitude")

    active_snapshot = get_active_location()
    target_city = _clean_text(city) if city else active_snapshot.get("place")
    target_country = "" if city else active_snapshot.get("country", "")

    if use_lat is None and use_lon is None and not target_city:
        unavailable = {
            "status": "unavailable",
            "data_status": "unavailable",
            "location": "Unknown Location",
            "city": "Unknown Location",
            "country": "",
            "temp_c": None,
            "feels_like_c": None,
            "condition": "Unavailable",
            "humidity": None,
            "wind_kmph": None,
            "latitude": None,
            "longitude": None,
            "source": "None",
            "last_updated": None,
        }
        unavailable["spoken_text"] = format_weather_speech(unavailable)
        unavailable["speech"] = unavailable["spoken_text"]
        return unavailable

    now_ts = time.time()
    cache_key = (
        f"{(target_city or '').lower()}|{round(use_lat, 3) if use_lat is not None else 'none'}|"
        f"{round(use_lon, 3) if use_lon is not None else 'none'}"
    )

    with _STATE_LOCK:
        cached_entry = _WEATHER_CACHE.get(cache_key)
        if cached_entry and (now_ts - cached_entry["cached_at"] < CACHE_TTL_SECONDS):
            fresh_cached = dict(cached_entry["data"])
            return fresh_cached

    # 1. Try wttr.in
    # If city was explicitly requested without coordinates, query by city; otherwise use validated coords
    if city and lat is None:
        live_data = fetch_weather_wttr(city=target_city)
    elif use_lat is not None and use_lon is not None:
        live_data = fetch_weather_wttr(lat=use_lat, lon=use_lon)
    else:
        live_data = fetch_weather_wttr(city=target_city)

    # 2. Try Open-Meteo fallback if coordinates are available
    if not live_data and use_lat is not None and use_lon is not None:
        live_data = fetch_weather_openmeteo(
            lat=use_lat,
            lon=use_lon,
            city_name=target_city,
            country_name=target_country,
        )

    if live_data:
        if target_city and (live_data.get("location") in ("your area", "", None)):
            live_data["location"] = target_city

        updated_iso = _now_iso()
        live_data["status"] = "ok"
        live_data["data_status"] = "live"
        live_data["city"] = live_data.get("location", target_city or "Unknown")
        live_data["latitude"] = use_lat
        live_data["longitude"] = use_lon
        live_data["last_updated"] = updated_iso
        live_data["spoken_text"] = format_weather_speech(live_data)
        live_data["speech"] = live_data["spoken_text"]

        with _STATE_LOCK:
            _WEATHER_CACHE[cache_key] = {
                "cached_at": now_ts,
                "data": dict(live_data),
            }
        return live_data

    # 3. Live providers failed — return stale cached data if available (marked honestly as 'cached')
    with _STATE_LOCK:
        stale_entry = _WEATHER_CACHE.get(cache_key)
    if stale_entry:
        stale = dict(stale_entry["data"])
        stale["status"] = "cached"
        stale["data_status"] = "cached"
        stale["source"] = f"{stale.get('source', 'Weather API')} (Cached)"
        stale["spoken_text"] = format_weather_speech(stale)
        stale["speech"] = stale["spoken_text"]
        return stale

    # 4. Completely unavailable — NEVER fabricate fake temperatures or weather conditions
    unavailable = {
        "status": "unavailable",
        "data_status": "unavailable",
        "location": target_city or "your area",
        "city": target_city or "your area",
        "country": target_country,
        "temp_c": None,
        "feels_like_c": None,
        "condition": "Unavailable",
        "humidity": None,
        "wind_kmph": None,
        "latitude": use_lat,
        "longitude": use_lon,
        "source": "Unavailable",
        "last_updated": None,
    }
    unavailable["spoken_text"] = format_weather_speech(unavailable)
    unavailable["speech"] = unavailable["spoken_text"]
    return unavailable


if __name__ == "__main__":
    print("Testing Weather Service:")
    w = get_current_weather()
    print("Weather Metrics:", json.dumps(w, indent=2))
    print("\n--- Spoken Output ---")
    print(w["spoken_text"])
