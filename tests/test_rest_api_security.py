"""In-process REST API security, authentication, validation, and rate-limit tests."""
import io
import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from src.core.bot import WakeUpBot
from src.data.database import DatabaseManager
from src.server.web import BotAPIServer, BotRequestHandler, MAX_REQUEST_BODY_SIZE


class _FakeSocket:
    """In-memory socket emulation for executing BotRequestHandler without TCP bindings."""

    def __init__(self, raw_request: bytes):
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode, *args, **kwargs):
        if "r" in mode:
            return self._rfile
        return self._wfile

    def sendall(self, data: bytes):
        self._wfile.write(data)

    def close(self):
        pass


def _dispatch_request(method: str, path: str, headers: dict = None, body: bytes = b"") -> tuple[int, dict, dict]:
    headers = dict(headers or {})
    if "Host" not in headers:
        headers["Host"] = "127.0.0.1:8000"
    if body and "Content-Length" not in headers:
        headers["Content-Length"] = str(len(body))

    lines = [f"{method} {path} HTTP/1.1"]
    for k, v in headers.items():
        lines.append(f"{k}: {v}")
    raw_req = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + body

    sock = _FakeSocket(raw_req)
    mock_server = MagicMock()
    BotRequestHandler(sock, ("127.0.0.1", 54321), mock_server)

    raw_resp = sock._wfile.getvalue()
    head, _, resp_body = raw_resp.partition(b"\r\n\r\n")
    head_lines = head.decode("utf-8", errors="replace").split("\r\n")
    status_code = int(head_lines[0].split(" ")[1])
    resp_headers = {}
    for hl in head_lines[1:]:
        if ":" in hl:
            hk, hv = hl.split(":", 1)
            resp_headers[hk.strip().lower()] = hv.strip()

    parsed_json = {}
    if "application/json" in resp_headers.get("content-type", ""):
        try:
            parsed_json = json.loads(resp_body.decode("utf-8"))
        except Exception:
            parsed_json = {}
    return status_code, resp_headers, parsed_json


class TestRestApiSecurityAndValidation(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_api.db")
        DatabaseManager.reset_instances(self.db_path)
        self.bot = WakeUpBot(db_path=self.db_path)
        self.bot.voice.speak = MagicMock()
        BotAPIServer.bot_instance = self.bot
        BotAPIServer.set_api_token("test-local-secret-token-12345")
        BotAPIServer.reset_rate_limiters()

    def tearDown(self):
        self.bot.shutdown()
        DatabaseManager.reset_instances(self.db_path)
        self.temp_dir.cleanup()

    def _auth_headers(self, extra: dict = None) -> dict:
        h = {
            "X-JAD-Token": "test-local-secret-token-12345",
            "Content-Type": "application/json",
            "Origin": "http://localhost:8000",
        }
        if extra:
            h.update(extra)
        return h

    def test_unauthorized_requests_rejected_401(self):
        """Protected GET and POST endpoints must reject missing or wrong API tokens with 401."""
        for method, path, body in [
            ("GET", "/api/weather", b""),
            ("GET", "/api/news", b""),
            ("POST", "/api/chat", b'{"message": "hello"}'),
            ("POST", "/api/set-alarm-time", b'{"hour": 7, "minute": 0}'),
            ("POST", "/api/trigger-routine", b"{}"),
            ("POST", "/api/toggle-sleep", b"{}"),
        ]:
            status, _, data = _dispatch_request(
                method,
                path,
                headers={"Content-Type": "application/json", "X-JAD-Token": "wrong-token"},
                body=body,
            )
            self.assertEqual(status, 401, f"Expected 401 for {method} {path}, got {status}")
            self.assertIn("Unauthorized", data.get("error", ""))

    def test_host_and_origin_validation_blocks_external(self):
        """External Host (DNS rebinding) and external/null Origin must return 403 Forbidden."""
        status_host, _, _ = _dispatch_request("GET", "/api/status", headers={"Host": "evil.attacker.com:8000"})
        self.assertEqual(status_host, 403)

        status_origin, _, _ = _dispatch_request(
            "GET", "/api/status", headers={"Origin": "https://attacker.example"}
        )
        self.assertEqual(status_origin, 403)

        status_null_origin, _, _ = _dispatch_request("GET", "/api/status", headers={"Origin": "null"})
        self.assertEqual(status_null_origin, 403)

    def test_content_type_and_size_validation(self):
        """Enforces JSON Content-Type (415), negative/invalid Content-Length (400), and 64KB cap (413)."""
        status_415, _, _ = _dispatch_request(
            "POST",
            "/api/chat",
            headers={"X-JAD-Token": "test-local-secret-token-12345", "Content-Type": "text/plain"},
            body=b'{"message": "hi"}',
        )
        self.assertEqual(status_415, 415)

        status_neg, _, _ = _dispatch_request(
            "POST",
            "/api/chat",
            headers={"X-JAD-Token": "test-local-secret-token-12345", "Content-Length": "-5"},
        )
        self.assertEqual(status_neg, 400)

        oversized = json.dumps({"message": "X" * (MAX_REQUEST_BODY_SIZE + 512)}).encode("utf-8")
        status_413, _, _ = _dispatch_request(
            "POST",
            "/api/chat",
            headers=self._auth_headers(),
            body=oversized,
        )
        self.assertEqual(status_413, 413)

    def test_invalid_coordinates_and_alarm_payloads_rejected_400(self):
        """Invalid numeric coordinates and alarm bounds return 400 without exposing stack traces."""
        bad_coords = [
            {"latitude": 95.0, "longitude": 88.0},
            {"latitude": 22.0, "longitude": 200.0},
            {"latitude": 22.0},
            {"latitude": True, "longitude": 88.0},
            {},
        ]
        for payload in bad_coords:
            status, _, data = _dispatch_request(
                "POST",
                "/api/location",
                headers=self._auth_headers(),
                body=json.dumps(payload).encode("utf-8"),
            )
            self.assertEqual(status, 400, f"Expected 400 for {payload}, got {status}: {data}")
            self.assertIn("error", data)

        for bad_alarm in [{"hour": 25, "minute": 0}, {"hour": 7, "minute": 99}, {"hour": "abc"}]:
            status, _, _ = _dispatch_request(
                "POST",
                "/api/set-alarm-time",
                headers=self._auth_headers(),
                body=json.dumps(bad_alarm).encode("utf-8"),
            )
            self.assertEqual(status, 400)

    def test_valid_authenticated_endpoints_and_snooze(self):
        """Authenticated API calls for status, set-alarm-time, snooze, and chat succeed cleanly."""
        status, _, status_data = _dispatch_request("GET", "/api/status", headers=self._auth_headers())
        self.assertEqual(status, 200)
        self.assertIn("alarm_hour", status_data)
        self.assertIn("mode", status_data)

        status_set, _, set_data = _dispatch_request(
            "POST",
            "/api/set-alarm-time",
            headers=self._auth_headers(),
            body=json.dumps({"hour": 7, "minute": 15}).encode("utf-8"),
        )
        self.assertEqual(status_set, 200)
        self.assertIn("7:15 AM", set_data["message"])

        status_snooze, _, snooze_data = _dispatch_request(
            "POST",
            "/api/snooze-alarm",
            headers=self._auth_headers(),
            body=json.dumps({"minutes": 10}).encode("utf-8"),
        )
        self.assertEqual(status_snooze, 200)
        self.assertEqual(snooze_data["status"], "snoozed")
        self.assertEqual(snooze_data["minutes"], 10)

    def test_rate_limiting_returns_429(self):
        """Exceeding action rate limit triggers HTTP 429 with Retry-After header."""
        BotAPIServer.action_limiter.max_requests = 3
        try:
            for i in range(3):
                s, _, _ = _dispatch_request(
                    "POST",
                    "/api/chat",
                    headers=self._auth_headers(),
                    body=json.dumps({"message": f"hello {i}"}).encode("utf-8"),
                )
                self.assertEqual(s, 200)

            s_limited, hdrs, err_data = _dispatch_request(
                "POST",
                "/api/chat",
                headers=self._auth_headers(),
                body=json.dumps({"message": "hello 4"}).encode("utf-8"),
            )
            self.assertEqual(s_limited, 429)
            self.assertIn("retry-after", hdrs)
            self.assertIn("Rate limit", err_data.get("error", ""))
        finally:
            BotAPIServer.action_limiter.max_requests = 40
            BotAPIServer.reset_rate_limiters()

    def test_path_traversal_blocked(self):
        for bad_path in ("/../../../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd", "/..\\..\\etc\\passwd"):
            s, _, _ = _dispatch_request("GET", bad_path)
            self.assertIn(s, (400, 403, 404))


if __name__ == "__main__":
    unittest.main()
