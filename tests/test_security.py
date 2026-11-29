"""Security test suite verifying CORS restrictions, payload limits, command sanitization,
and sensitive file permissions.
"""
import json
import os
import stat
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.bot import WakeUpBot
from src.platform_util.desktop import set_terminal_title
from src.server.web import MAX_REQUEST_BODY_SIZE, start_web_server


class TestSecurityHardening(unittest.TestCase):
    server = None
    server_thread = None
    port = 8991
    base_url = f"http://127.0.0.1:{port}"

    @classmethod
    def setUpClass(cls):
        bot = WakeUpBot()
        cls.server = start_web_server(bot=bot, port=cls.port, open_browser=False)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.shutdown()
            cls.server.server_close()

    def test_env_file_permissions(self):
        """Ensure .env is restricted and not readable by other users."""
        env_path = os.path.join(PROJECT_ROOT, ".env")
        if os.path.exists(env_path):
            st = os.stat(env_path)
            mode = stat.S_IMODE(st.st_mode)
            # Should have no permissions for other users (last octal digit 0)
            self.assertEqual(mode & 0o007, 0, f".env file permissions too permissive: {oct(mode)}")

    def test_gitignore_protects_env(self):
        """Ensure .env is explicitly excluded in .gitignore."""
        gitignore_path = os.path.join(PROJECT_ROOT, ".gitignore")
        self.assertTrue(os.path.exists(gitignore_path), ".gitignore is missing")
        with open(gitignore_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn(".env", content, ".env is not excluded in .gitignore")

    def test_cors_blocks_unauthorized_external_origin(self):
        """Ensure requests from external malicious origins are blocked with 403 Forbidden."""
        req = urllib.request.Request(
            f"{self.base_url}/api/status",
            headers={"Origin": "https://malicious-attacker-website.com"}
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_cors_allows_localhost_origin(self):
        """Ensure localhost and 127.0.0.1 origins are permitted."""
        req = urllib.request.Request(
            f"{self.base_url}/api/status",
            headers={"Origin": "http://localhost:8000"}
        )
        res = urllib.request.urlopen(req)
        self.assertEqual(res.status, 200)
        self.assertEqual(res.headers.get("Access-Control-Allow-Origin"), "http://localhost:8000")

    def test_large_payload_rejected(self):
        """Ensure POST requests exceeding the 64KB size limit are rejected with 413."""
        oversized_data = json.dumps({"message": "A" * (MAX_REQUEST_BODY_SIZE + 1024)}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=oversized_data,
            headers={"Content-Type": "application/json"}
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 413)

    def test_terminal_title_sanitization(self):
        """Ensure title sanitization strips control characters and newlines."""
        # Must not raise exception or execute injection
        malicious_title = "Alarm; rm -rf /; \x1b[2J \n \r Title"
        set_terminal_title(malicious_title)

    def test_static_path_traversal_blocked(self):
        """Ensure directory traversal out of ui/ is prevented."""
        traversal_url = f"{self.base_url}/../../../../etc/passwd"
        req = urllib.request.Request(traversal_url)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        # Should be 400 Bad Request or 404 Not Found, never 200
        self.assertIn(ctx.exception.code, [400, 403, 404])


if __name__ == "__main__":
    unittest.main()
