"""Unit tests verifying cross-platform desktop functionality for macOS and Windows."""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.audio.alarm import ALARM_FILE, AlarmController
from src.platform_util.desktop import (
    DesktopSleepPreventer,
    get_platform_name,
    show_desktop_notification,
)
from src.audio.voice import VoiceEngine


class TestDesktopSupport(unittest.TestCase):

    def test_platform_name_detection(self):
        name = get_platform_name()
        self.assertIsInstance(name, str)
        self.assertTrue(len(name) > 0)

    @patch("src.platform_util.desktop.platform.system", return_value="Windows")
    @patch("src.platform_util.desktop.is_termux", return_value=False)
    def test_platform_name_windows(self, mock_termux, mock_sys):
        name = get_platform_name()
        self.assertIn("Windows", name)

    @patch("src.platform_util.desktop.platform.system", return_value="Darwin")
    @patch("src.platform_util.desktop.is_termux", return_value=False)
    def test_platform_name_mac(self, mock_termux, mock_sys):
        name = get_platform_name()
        self.assertIn("macOS", name)

    @patch("src.platform_util.desktop.subprocess.run")
    @patch("src.platform_util.desktop.platform.system", return_value="Windows")
    @patch("src.platform_util.desktop.is_termux", return_value=False)
    def test_windows_notification_command(self, mock_termux, mock_sys, mock_run):
        show_desktop_notification("Test Title", "Test Message")
        self.assertTrue(mock_run.called)
        args, kwargs = mock_run.call_args
        cmd = args[0]
        self.assertEqual(cmd[0], "powershell")
        # Ensure title and message are passed as separate arguments, not string-interpolated
        self.assertIn("Test Title", cmd)
        self.assertIn("Test Message", cmd)

    @patch("src.platform_util.desktop.subprocess.run")
    @patch("src.platform_util.desktop.platform.system", return_value="Darwin")
    @patch("src.platform_util.desktop.shutil.which", return_value="/usr/bin/osascript")
    @patch("src.platform_util.desktop.is_termux", return_value=False)
    def test_mac_notification_command(self, mock_termux, mock_which, mock_sys, mock_run):
        show_desktop_notification("Morning", "Wake up")
        self.assertTrue(mock_run.called)
        args, kwargs = mock_run.call_args
        cmd = args[0]
        self.assertEqual(cmd[0], "osascript")
        # Arguments should be passed separately as argv
        self.assertIn("Morning", cmd)
        self.assertIn("Wake up", cmd)

    @patch("src.audio.voice.subprocess.run")
    def test_windows_native_tts_command(self, mock_run):
        v = VoiceEngine()
        v._speak_windows_native("Good morning Boss")
        self.assertTrue(mock_run.called)
        args, kwargs = mock_run.call_args
        cmd = args[0]
        self.assertEqual(cmd[0], "powershell")
        self.assertIn("System.Speech", cmd[4])
        self.assertIn("Good morning Boss", cmd)

    def test_alarm_file_generation(self):
        alarm = AlarmController()
        self.assertTrue(os.path.exists(ALARM_FILE))
        self.assertGreater(os.path.getsize(ALARM_FILE), 1000)

    @patch("src.platform_util.desktop.platform.system", return_value="Windows")
    @patch("src.platform_util.desktop.is_termux", return_value=False)
    def test_windows_sleep_preventer(self, mock_termux, mock_sys):
        preventer = DesktopSleepPreventer()
        mock_windll = MagicMock()
        with patch.object(sys.modules["src.platform_util.desktop"].ctypes, "windll", mock_windll, create=True):
            preventer.activate()
            self.assertTrue(preventer._is_active)
            preventer.deactivate()
            self.assertFalse(preventer._is_active)


if __name__ == "__main__":
    unittest.main()
