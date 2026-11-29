"""Web Server: Security-hardened local HTTP server providing authenticated REST API
and serving the animated AI Bot Agent UI on http://127.0.0.1:<port>.
"""
import hmac
import json
import logging
import os
import secrets
import threading
import time
import urllib.parse
from collections import defaultdict, deque
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Deque, Dict, Optional

try:
    from src.core.config import (
        ALARM_FILE,
        ALARM_HOUR,
        ALARM_MINUTE,
        BASE_DIR,
        JAD_API_TOKEN,
        TIMEZONE,
        USER_TITLE,
        get_time_of_day,
        get_time_of_day_greeting,
        get_welcome_greeting,
    )
    from src.core.validation import (
        ChatRequest,
        LocationRequest,
        SchemaValidationError,
        SetAlarmRequest,
        SnoozeAlarmRequest,
        SpeakRequest,
        validate_payload,
        validate_safe_path,
    )
    from src.platform_util.desktop import get_platform_name
    from src.services.news import fetch_news_via_rss, get_conversational_chat_reply, get_morning_news_speech
    from src.services.weather import (
        get_active_location,
        get_current_weather,
        search_place_coordinates,
        set_active_location,
    )
except ImportError:
    from config import (
        ALARM_FILE,
        ALARM_HOUR,
        ALARM_MINUTE,
        BASE_DIR,
        JAD_API_TOKEN,
        TIMEZONE,
        USER_TITLE,
        get_time_of_day,
        get_time_of_day_greeting,
        get_welcome_greeting,
    )
    from src.core.validation import (
        ChatRequest,
        LocationRequest,
        SchemaValidationError,
        SetAlarmRequest,
        SnoozeAlarmRequest,
        SpeakRequest,
        validate_payload,
        validate_safe_path,
    )
    from desktop_helper import get_platform_name
    from news_service import fetch_news_via_rss, get_conversational_chat_reply, get_morning_news_speech
    from services.weather import (
        get_active_location,
        get_current_weather,
        search_place_coordinates,
        set_active_location,
    )

logger = logging.getLogger("JadBot.WebServer")

UI_DIR = os.path.realpath(os.path.join(BASE_DIR, "ui"))
MAX_REQUEST_BODY_SIZE = 65536  # 64 KB
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1"}


class SlidingWindowRateLimiter:
    """Thread-safe per-IP sliding-window rate limiter."""

    def __init__(self, max_requests: int = 120, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._buckets[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                retry_after = max(1, int(q[0] + self.window_seconds - now) + 1)
                return False, retry_after
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


class BotAPIServer:
    """Thread-safe shared state & auth configuration for the local Web API."""

    bot_instance = None
    _state_lock = threading.RLock()
    agent_state = "idle"
    last_spoken_message = f"Hello {USER_TITLE}, how may I help you?"
    transcript: Deque[Dict[str, str]] = deque(
        [{"sender": "bot", "text": f"Hello {USER_TITLE}, how may I help you?"}],
        maxlen=100,
    )
    _api_token: str = JAD_API_TOKEN.strip() if JAD_API_TOKEN and JAD_API_TOKEN.strip() else secrets.token_urlsafe(32)
    general_limiter = SlidingWindowRateLimiter(max_requests=240, window_seconds=60)
    action_limiter = SlidingWindowRateLimiter(max_requests=40, window_seconds=60)

    @classmethod
    def get_api_token(cls) -> str:
        with cls._state_lock:
            return cls._api_token

    @classmethod
    def set_api_token(cls, token: str) -> None:
        with cls._state_lock:
            cls._api_token = token.strip()

    @classmethod
    def set_agent_state(cls, new_state: str) -> None:
        with cls._state_lock:
            cls.agent_state = new_state

    @classmethod
    def get_agent_state(cls) -> str:
        with cls._state_lock:
            return cls.agent_state

    @classmethod
    def append_transcript(cls, sender: str, text: str) -> None:
        with cls._state_lock:
            cls.transcript.append({"sender": sender, "text": text})
            if sender == "bot":
                cls.last_spoken_message = text

    @classmethod
    def get_transcript_snapshot(cls, limit: int = 20) -> list:
        with cls._state_lock:
            items = list(cls.transcript)
        return items[-limit:]

    @classmethod
    def reset_rate_limiters(cls) -> None:
        cls.general_limiter.reset()
        cls.action_limiter.reset()


class BotRequestHandler(SimpleHTTPRequestHandler):
    """Handles static UI file delivery and authenticated REST API requests."""

    server_version = "JAD-HTTP/2.0"
    sys_version = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=UI_DIR, **kwargs)

    def log_message(self, format, *args):
        """Route HTTP access logs cleanly through structured logger at DEBUG level."""
        logger.debug("HTTP %s - %s", self.client_address[0] if self.client_address else "-", format % args)

    def version_string(self) -> str:
        return "JAD-HTTP/2.0"

    def _get_client_ip(self) -> str:
        return self.client_address[0] if self.client_address else "127.0.0.1"

    def _is_valid_host(self) -> bool:
        """Prevent DNS rebinding by validating the HTTP Host header."""
        raw_host = (self.headers.get("Host") or "").strip()
        if not raw_host:
            return True  # HTTP/1.0 or local direct socket without Host
        # Parse host[:port] or [::1]:port
        parsed = urllib.parse.urlparse(f"http://{raw_host}")
        hostname = (parsed.hostname or "").lower()
        return hostname in ALLOWED_HOSTS

    def _is_allowed_origin(self) -> bool:
        """Verify Origin header is absent (same-origin/direct) or strictly localhost/127.0.0.1."""
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        if origin.lower() == "null":
            return False
        parsed = urllib.parse.urlparse(origin)
        return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in ALLOWED_HOSTS

    def _is_authenticated(self) -> bool:
        """Verifies local API token from X-JAD-Token or Authorization: Bearer header."""
        expected = BotAPIServer.get_api_token()
        provided = (self.headers.get("X-JAD-Token") or "").strip()
        if not provided:
            auth = (self.headers.get("Authorization") or "").strip()
            if auth.lower().startswith("bearer "):
                provided = auth[7:].strip()
        if not provided or not expected:
            return False
        return hmac.compare_digest(provided, expected)

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-XSS-Protection", "1; mode=block")

    def _send_json_response(self, data: dict, status: int = 200, extra_headers: Optional[Dict[str, str]] = None) -> None:
        """Sends a sanitized JSON response with strict CORS and security headers."""
        encoded = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()

        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)

        if self._is_allowed_origin():
            origin = self.headers.get("Origin") or "http://localhost:8000"
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-JAD-Token, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        self.end_headers()
        self.wfile.write(encoded)

    def _send_json_error(self, status: int, message: str, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self._send_json_response({"error": message}, status=status, extra_headers=extra_headers)

    def _check_rate_limit(self, is_action: bool = False) -> bool:
        ip = self._get_client_ip()
        limiter = BotAPIServer.action_limiter if is_action else BotAPIServer.general_limiter
        allowed, retry_after = limiter.allow(ip)
        if not allowed:
            self._send_json_error(
                HTTPStatus.TOO_MANY_REQUESTS,
                "Rate limit exceeded. Please wait before retrying.",
                extra_headers={"Retry-After": str(retry_after)},
            )
            return False
        return True

    def _has_path_traversal(self, raw_path: str) -> bool:
        decoded = urllib.parse.unquote(raw_path)
        if "\x00" in decoded or "\\" in decoded:
            return True
        segments = [seg for seg in decoded.split("/") if seg]
        return any(seg == ".." for seg in segments)

    def do_OPTIONS(self):
        if not self._is_valid_host() or not self._is_allowed_origin():
            self._send_json_error(HTTPStatus.FORBIDDEN, "Cross-origin or untrusted host request forbidden.")
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        origin = self.headers.get("Origin") or "http://localhost:8000"
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-JAD-Token, Authorization")
        self.send_header("Access-Control-Max-Age", "600")
        self._send_security_headers()
        self.end_headers()

    def do_GET(self):
        if not self._is_valid_host() or not self._is_allowed_origin():
            self._send_json_error(HTTPStatus.FORBIDDEN, "Cross-origin or untrusted host request forbidden.")
            return

        if not self._check_rate_limit(is_action=False):
            return

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if self._has_path_traversal(path):
            self._send_json_error(HTTPStatus.FORBIDDEN, "Access denied.")
            return

        if path == "/api/status":
            self._handle_status()
            return
        elif path == "/api/news":
            if not self._is_authenticated():
                self._send_json_error(HTTPStatus.UNAUTHORIZED, "Unauthorized. Valid local API token required.")
                return
            self._handle_get_news()
            return
        elif path == "/api/weather":
            if not self._is_authenticated():
                self._send_json_error(HTTPStatus.UNAUTHORIZED, "Unauthorized. Valid local API token required.")
                return
            self._handle_get_weather()
            return
        elif path == "/alarm_sound.wav":
            try:
                safe_alarm = validate_safe_path(ALARM_FILE, allowed_dirs=[BASE_DIR], allowed_extensions=[".wav"])
                if os.path.isfile(safe_alarm):
                    with open(safe_alarm, "rb") as f:
                        content = f.read()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(content)))
                    self._send_security_headers()
                    self.end_headers()
                    self.wfile.write(content)
                    return
            except SchemaValidationError:
                self._send_json_error(HTTPStatus.FORBIDDEN, "Access denied.")
                return
            self._send_json_error(HTTPStatus.NOT_FOUND, "Alarm audio not found.")
            return

        # Serve static UI files safely inside UI_DIR
        target_rel = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
        try:
            resolved = validate_safe_path(os.path.join(UI_DIR, target_rel), allowed_dirs=[UI_DIR])
        except SchemaValidationError:
            self._send_json_error(HTTPStatus.FORBIDDEN, "Access denied.")
            return

        if not os.path.isfile(resolved):
            self._send_json_error(HTTPStatus.NOT_FOUND, "Resource not found.")
            return

        if os.path.basename(resolved) == "index.html":
            self._serve_index_html_with_token(resolved)
            return

        self.path = "/" + os.path.relpath(resolved, UI_DIR).replace(os.sep, "/")
        return super().do_GET()

    def _serve_index_html_with_token(self, index_path: str) -> None:
        """Serves index.html with an injected ephemeral local API token meta tag."""
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                html = f.read()
            token = BotAPIServer.get_api_token()
            meta_tag = f'  <meta name="jad-api-token" content="{token}">\n</head>'
            if "</head>" in html:
                html = html.replace("</head>", meta_tag, 1)
            encoded = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(encoded)
        except Exception as exc:
            logger.error("Error serving index.html: %s", exc)
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Could not load UI.")

    def do_POST(self):
        if not self._is_valid_host() or not self._is_allowed_origin():
            self._send_json_error(HTTPStatus.FORBIDDEN, "Cross-origin or untrusted host request forbidden.")
            return

        # Enforce payload size limit before authentication/reading to mitigate memory DoS
        raw_len = (self.headers.get("Content-Length") or "0").strip()
        try:
            content_length = int(raw_len)
        except ValueError:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "Invalid Content-Length header.")
            return

        if content_length < 0:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "Invalid negative Content-Length.")
            return
        if content_length > MAX_REQUEST_BODY_SIZE:
            self._send_json_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Payload exceeds 64KB limit.")
            return

        if not self._is_authenticated():
            self._send_json_error(HTTPStatus.UNAUTHORIZED, "Unauthorized. Valid local API token required.")
            return

        if not self._check_rate_limit(is_action=True):
            return

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        body: dict = {}
        if content_length > 0:
            content_type = (self.headers.get("Content-Type") or "").lower()
            if "application/json" not in content_type:
                self._send_json_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Content-Type must be application/json.")
                return
            try:
                raw_body = self.rfile.read(content_length).decode("utf-8")
                parsed_json = json.loads(raw_body)
                if not isinstance(parsed_json, dict):
                    raise ValueError("JSON root must be an object.")
                body = parsed_json
            except Exception:
                self._send_json_error(HTTPStatus.BAD_REQUEST, "Invalid JSON payload.")
                return

        try:
            if path == "/api/test-alarm":
                self._handle_test_alarm()
            elif path == "/api/stop-alarm":
                self._handle_stop_alarm()
            elif path == "/api/snooze-alarm":
                self._handle_snooze_alarm(body)
            elif path == "/api/trigger-routine":
                self._handle_trigger_routine()
            elif path == "/api/welcome":
                self._handle_welcome()
            elif path == "/api/chat":
                self._handle_chat(body)
            elif path == "/api/speak":
                self._handle_speak(body)
            elif path == "/api/toggle-sleep":
                self._handle_toggle_sleep()
            elif path == "/api/location":
                self._handle_location(body)
            elif path == "/api/set-alarm-time":
                self._handle_set_alarm_time(body)
            elif path == "/api/wake":
                self._handle_wake()
            elif path == "/api/sleep":
                self._handle_sleep()
            elif path == "/api/standby":
                self._handle_standby()
            else:
                self._send_json_error(HTTPStatus.NOT_FOUND, "Endpoint not found.")
        except SchemaValidationError as exc:
            self._send_json_error(HTTPStatus.BAD_REQUEST, str(exc))
        except Exception as exc:
            logger.exception("Unhandled API exception on %s: %s", path, exc)
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Internal server error.")

    def _handle_status(self):
        bot = BotAPIServer.bot_instance
        active_loc = get_active_location()
        if bot:
            now = bot.get_current_time()
            is_ringing = bool(bot.alarm.is_ringing)
            sleep_active = bool(bot.sleep_preventer._is_active)
            is_custom = bot.custom_alarm_hour is not None
            eff_hour, eff_min, eff_desc = bot.get_alarm_time_for_date(now.date())
            custom_time = f"{bot.custom_alarm_hour:02d}:{bot.custom_alarm_minute:02d}" if is_custom else None
            snooze_until = bot.snooze_until.isoformat() if getattr(bot, "snooze_until", None) else None
            bot_mode = bot.state
        else:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            now = datetime.now(ZoneInfo(TIMEZONE))
            is_ringing = False
            sleep_active = False
            is_custom = False
            eff_hour, eff_min = ALARM_HOUR, ALARM_MINUTE
            eff_desc = "Default Schedule"
            custom_time = None
            snooze_until = None
            bot_mode = "STANDBY"

        if is_ringing:
            BotAPIServer.set_agent_state("ringing")
        elif BotAPIServer.get_agent_state() == "ringing" and not is_ringing:
            BotAPIServer.set_agent_state("idle")

        with BotAPIServer._state_lock:
            last_spoken = BotAPIServer.last_spoken_message
        is_authed = self._is_authenticated()

        data = {
            "platform": get_platform_name(),
            "timezone": TIMEZONE,
            "user_title": USER_TITLE,
            "mode": bot_mode,
            "alarm_hour": eff_hour,
            "alarm_minute": eff_min,
            "alarm_schedule_desc": eff_desc,
            "current_time_str": now.strftime("%d/%m/%Y %I:%M:%S %p"),
            "current_time_iso": now.isoformat(),
            "is_ringing": is_ringing,
            "sleep_prevention_active": sleep_active,
            "agent_state": BotAPIServer.get_agent_state(),
            "last_spoken": last_spoken if is_authed else "",
            "transcript": BotAPIServer.get_transcript_snapshot(20) if is_authed else [],
            "is_custom_alarm": is_custom,
            "custom_alarm_time": custom_time,
            "snooze_until": snooze_until,
            "location": active_loc,
            "time_of_day": get_time_of_day(now),
            "greeting": get_time_of_day_greeting(now),
        }
        self._send_json_response(data)

    def _handle_test_alarm(self):
        bot = BotAPIServer.bot_instance
        if not bot:
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Bot instance not initialized.")
            return
        if bot.alarm.is_ringing:
            self._send_json_response({"status": "Alarm is already ringing"})
            return

        def _ring_5s():
            BotAPIServer.set_agent_state("ringing")
            started = bot.alarm.start_ringing()
            if started:
                time.sleep(5)
                bot.alarm.stop_ringing()
            BotAPIServer.set_agent_state("idle")

        threading.Thread(target=_ring_5s, daemon=True, name="TestAlarmThread").start()
        self._send_json_response({"status": "Alarm test started for 5 seconds"})

    def _handle_stop_alarm(self):
        bot = BotAPIServer.bot_instance
        if not bot:
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Bot instance not initialized.")
            return
        msg = bot.dismiss_alarm() if hasattr(bot, "dismiss_alarm") else f"Alarm silenced. {get_time_of_day_greeting()} {USER_TITLE}!"
        if not hasattr(bot, "dismiss_alarm"):
            bot.alarm.stop_ringing()
        BotAPIServer.set_agent_state("idle")
        BotAPIServer.append_transcript("user", "Dismiss Alarm")
        BotAPIServer.append_transcript("bot", msg)
        self._send_json_response({"status": "Alarm silenced", "message": msg})

    def _handle_snooze_alarm(self, body: dict):
        bot = BotAPIServer.bot_instance
        if not bot:
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Bot instance not initialized.")
            return
        req = validate_payload(SnoozeAlarmRequest, body)
        msg = bot.snooze_alarm(minutes=req.minutes)
        BotAPIServer.set_agent_state("idle")
        BotAPIServer.append_transcript("bot", msg)
        self._send_json_response({"status": "snoozed", "minutes": req.minutes, "message": msg})

    def _handle_trigger_routine(self):
        bot = BotAPIServer.bot_instance
        if not bot:
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Bot instance not initialized.")
            return
        if getattr(bot, "_routine_active", False):
            self._send_json_response({"status": "Routine already running"})
            return
        threading.Thread(target=bot.trigger_morning_routine, daemon=True, name="MorningRoutineThread").start()
        self._send_json_response({"status": "Routine triggered"})

    def _handle_get_news(self):
        headlines = fetch_news_via_rss(max_items=6)
        self._send_json_response({
            "headlines": headlines,
            "data_status": "live" if headlines else "unavailable",
        })

    def _handle_get_weather(self):
        weather_data = get_current_weather()
        self._send_json_response(weather_data)

    def _handle_welcome(self):
        bot = BotAPIServer.bot_instance
        welcome_text = get_welcome_greeting()
        with BotAPIServer._state_lock:
            BotAPIServer.last_spoken_message = welcome_text
        if bot:
            threading.Thread(target=bot.speak_welcome_greeting, daemon=True, name="WelcomeSpeakThread").start()
        self._send_json_response({"message": welcome_text})

    def _handle_location(self, body: dict):
        req = validate_payload(LocationRequest, body)

        if req.latitude is not None and req.longitude is not None:
            weather_data = get_current_weather(lat=req.latitude, lon=req.longitude, persist_location=True)
            resolved_place = weather_data.get("location") or "your location"
            set_active_location(resolved_place, lat=req.latitude, lon=req.longitude, source="gps")
            loc = get_active_location()
            self._send_json_response({
                "status": "ok",
                "location": loc,
                "weather": weather_data,
                "message": f"Location updated to {loc['place']} ({req.latitude:.4f}, {req.longitude:.4f})",
            })
            return

        if req.place:
            result = search_place_coordinates(req.place)
            if result:
                weather_data = get_current_weather(lat=result["latitude"], lon=result["longitude"])
                self._send_json_response({
                    "status": "ok",
                    "location": result,
                    "weather": weather_data,
                    "message": f"Location set to {result['display_name']}.",
                })
                return
            self._send_json_response(
                {
                    "status": "not_found",
                    "error": f"Could not find coordinates for '{req.place}'. Please try another city or locality name.",
                },
                status=404,
            )
            return

    def _handle_set_alarm_time(self, body: dict):
        bot = BotAPIServer.bot_instance
        if not bot:
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Bot instance not initialized.")
            return

        req = validate_payload(SetAlarmRequest, body)
        if req.reset:
            msg = bot.reset_custom_alarm_time()
        else:
            msg = bot.set_custom_alarm_time(req.hour, req.minute)  # type: ignore[arg-type]

        BotAPIServer.append_transcript("bot", msg)

        def _speak():
            BotAPIServer.set_agent_state("speaking")
            bot.voice.speak(msg)
            BotAPIServer.set_agent_state("idle")

        threading.Thread(target=_speak, daemon=True, name="AlarmConfirmSpeakThread").start()
        self._send_json_response({"status": "ok", "message": msg})

    def _handle_chat(self, body: dict):
        bot = BotAPIServer.bot_instance
        req = validate_payload(ChatRequest, body)
        user_msg = req.message

        BotAPIServer.append_transcript("user", user_msg)
        cleaned = user_msg.lower()
        alarm_cmd = bot.parse_alarm_time_command(user_msg) if bot else None

        wake_match = bot.check_wake_word(user_msg) if bot else None
        is_wake = False
        if bot and bot.alarm.is_ringing:
            bot.dismiss_alarm() if hasattr(bot, "dismiss_alarm") else bot.alarm.stop_ringing()
            greeting = get_time_of_day_greeting()
            reply = f"{greeting} {USER_TITLE}! Alarm silenced. How can I help you today?"
            is_wake = True
            BotAPIServer.set_agent_state("speaking")
        elif wake_match or any(w in cleaned for w in [
            "hello jad", "hi jad", "wakeup jad", "wake up jad", "hey jad", "jad",
            "are you awake", "you awake", "wake up",
        ]):
            reply = wake_match or f"Yes {USER_TITLE}, I am awake. How may I help you?"
            is_wake = True
            if bot:
                bot.state = "ACTIVE"
                bot.wake_event.set()
            BotAPIServer.set_agent_state("listening")
        elif alarm_cmd and bot:
            if alarm_cmd[0] == "reset":
                reply = bot.reset_custom_alarm_time()
            elif alarm_cmd[0] == "set" and alarm_cmd[1] is not None:
                reply = bot.set_custom_alarm_time(alarm_cmd[1], alarm_cmd[2] or 0)
            else:
                reply = f"Understood, {USER_TITLE}."
        elif any(w in cleaned for w in [
            "good morning", "morning",
            "good noon", "noon",
            "good afternoon", "afternoon",
            "good evening", "evening",
            "hello", "hi", "hey",
        ]):
            tod = get_time_of_day()
            greeting = get_time_of_day_greeting()
            reply = f"{greeting} {USER_TITLE}! Wishing you a great {tod}. How can I assist?"
            is_wake = True
            BotAPIServer.set_agent_state("listening")
        elif any(w in cleaned for w in ["news", "headline", "headlines", "latest"]):
            reply = get_morning_news_speech()
        elif any(w in cleaned for w in ["weather", "temperature", "forecast", "climate", "rain", "umbrella", "how is the weather", "what is the weather"]):
            weather_data = get_current_weather()
            reply = weather_data.get("spoken_text", "Weather telemetry is currently unavailable.")
        elif any(w in cleaned for w in ["where am i", "my location", "where are you located", "current location"]):
            loc = get_active_location()
            lat_txt = f" (latitude {loc['latitude']:.4f}, longitude {loc['longitude']:.4f})" if loc.get("latitude") is not None else ""
            reply = f"Your current active location is set to {loc.get('place', 'Calcutta')}, {loc.get('country', 'India')}{lat_txt}, {USER_TITLE}."
        elif (
            any(cleaned.startswith(p) for p in ["i am in ", "in ", "at ", "from ", "currently in ", "my location is "])
            or (len(cleaned.split()) <= 3 and not any(w in cleaned for w in ["hello", "hi", "hey", "who", "what", "test", "routine", "no", "yes", "stop", "exit", "bye", "alarm"]))
        ):
            geo = search_place_coordinates(user_msg)
            if geo:
                w = get_current_weather(lat=geo["latitude"], lon=geo["longitude"])
                if w.get("data_status") != "unavailable" and w.get("temp_c") is not None:
                    reply = (
                        f"Location synchronized to {geo['display_name']} "
                        f"(lat: {geo['latitude']:.2f}, lon: {geo['longitude']:.2f}), {USER_TITLE}. "
                        f"Weather is currently {w.get('temp_c')} degrees Celsius with {str(w.get('condition', 'clear skies')).lower()}."
                    )
                else:
                    reply = f"Location synchronized to {geo['display_name']}, {USER_TITLE}. Live weather telemetry is currently unavailable."
            else:
                reply = get_conversational_chat_reply(user_msg)
        elif any(w in cleaned for w in ["that's all", "that is all", "stop", "exit", "bye", "thanks", "thank you"]):
            tod = get_time_of_day()
            reply = f"Have an outstanding {tod} ahead, {USER_TITLE}! I will stand by whenever you need me."
        else:
            reply = get_conversational_chat_reply(user_msg)

        BotAPIServer.append_transcript("bot", reply)

        if bot:
            def _async_speak():
                BotAPIServer.set_agent_state("speaking")
                bot.voice.speak(reply)
                BotAPIServer.set_agent_state("listening" if is_wake else "idle")

            threading.Thread(target=_async_speak, daemon=True, name="ChatSpeakThread").start()

        self._send_json_response({
            "reply": reply,
            "agent_state": "listening" if is_wake else "speaking",
            "is_wake": is_wake,
            "await_command_seconds": 15 if is_wake else 0,
        })

    def _handle_standby(self):
        bot = BotAPIServer.bot_instance
        standby_msg = f"No command received. Going to standby now, {USER_TITLE}."
        BotAPIServer.append_transcript("bot", standby_msg)
        BotAPIServer.set_agent_state("idle")
        if bot:
            bot.state = "STANDBY"

            def _async_speak():
                BotAPIServer.set_agent_state("speaking")
                bot.voice.speak(standby_msg)
                BotAPIServer.set_agent_state("idle")

            threading.Thread(target=_async_speak, daemon=True, name="StandbySpeakThread").start()
        self._send_json_response({"status": "standby", "message": standby_msg, "agent_state": "idle"})

    def _handle_speak(self, body: dict):
        bot = BotAPIServer.bot_instance
        req = validate_payload(SpeakRequest, body)
        if bot:
            def _async_speak():
                BotAPIServer.set_agent_state("speaking")
                bot.voice.speak(req.text)
                BotAPIServer.set_agent_state("idle")

            threading.Thread(target=_async_speak, daemon=True, name="SpeakThread").start()
        self._send_json_response({"status": "Speaking text"})

    def _handle_toggle_sleep(self):
        bot = BotAPIServer.bot_instance
        if not bot:
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Bot instance not initialized.")
            return
        preventer = bot.sleep_preventer
        if preventer._is_active:
            preventer.deactivate()
            state = False
        else:
            preventer.activate()
            state = True
        self._send_json_response({"sleep_prevention_active": state})

    def _handle_wake(self):
        bot = BotAPIServer.bot_instance
        if not bot:
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Bot instance not initialized.")
            return
        bot.state = "ACTIVE"
        bot.wake_event.set()
        BotAPIServer.set_agent_state("listening")
        self._send_json_response({"status": "Bot woke up", "state": "ACTIVE"})

    def _handle_sleep(self):
        bot = BotAPIServer.bot_instance
        if not bot:
            self._send_json_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Bot instance not initialized.")
            return
        bot.state = "STANDBY"
        BotAPIServer.set_agent_state("idle")
        self._send_json_response({"status": "Bot entered standby", "state": "STANDBY"})


def start_web_server(bot=None, port: int = 8000, open_browser: bool = True) -> ThreadingHTTPServer:
    """Starts the ThreadingHTTPServer bound strictly to 127.0.0.1."""
    import webbrowser
    BotAPIServer.bot_instance = bot
    server_address = ("127.0.0.1", int(port))

    try:
        httpd = ThreadingHTTPServer(server_address, BotRequestHandler)
    except OSError:
        port = 8080
        server_address = ("127.0.0.1", port)
        httpd = ThreadingHTTPServer(server_address, BotRequestHandler)

    httpd.daemon_threads = True
    url = f"http://localhost:{port}"
    print(f"\n✨ [Animated AI Agent UI] Online at {url}")

    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    return httpd


if __name__ == "__main__":
    from src.core.bot import WakeUpBot
    bot = WakeUpBot()
    server = start_web_server(bot, port=8000, open_browser=True)
    print("Serving AI Bot Agent UI. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping server.")
        server.shutdown()
        server.server_close()
        bot.shutdown()
