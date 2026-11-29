"""Automated tests for centralized AudioManager, speech concurrency, cancellation, and device errors."""
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from src.audio.voice import AudioManager, VoiceEngine, reset_voice_singleton


class TestAudioManagerAndVoice(unittest.TestCase):

    def setUp(self):
        reset_voice_singleton()

    def tearDown(self):
        reset_voice_singleton()

    def test_speech_serialization_prevents_overlap(self):
        """Concurrent speak() calls serialize via AudioManager._speech_lock without overlapping."""
        mgr = AudioManager()
        voice = VoiceEngine(audio_manager=mgr)

        active_count = 0
        max_concurrent = 0
        lock = threading.Lock()

        def fake_subprocess(cmd):
            nonlocal active_count, max_concurrent
            with lock:
                active_count += 1
                max_concurrent = max(max_concurrent, active_count)
            time.sleep(0.05)
            with lock:
                active_count -= 1
            return True

        voice.is_termux = False
        voice.has_say = True
        with patch.object(mgr, "run_tts_subprocess", side_effect=fake_subprocess):
            t1 = threading.Thread(target=voice.speak, args=("First sentence", True))
            t2 = threading.Thread(target=voice.speak, args=("Second sentence", True))
            t1.start()
            t2.start()
            t1.join(timeout=2)
            t2.join(timeout=2)

        self.assertEqual(max_concurrent, 1)

    def test_speech_cancellation_terminates_active_process(self):
        """cancel_speech() sets cancel event and terminates active TTS subprocess."""
        mgr = AudioManager()
        voice = VoiceEngine(audio_manager=mgr)

        mock_proc = MagicMock()
        mock_proc.poll.return_value = None  # Still running
        with mgr._tts_state_lock:
            mgr._tts_proc = mock_proc

        voice.cancel_speech()
        self.assertTrue(mgr._speech_cancel_event.is_set())
        mock_proc.terminate.assert_called_once()

    def test_missing_audio_device_and_permission_failure_handled(self):
        """VoiceEngine degrades gracefully when sr.Microphone raises OSError (permission/no device)."""
        with patch("src.audio.voice.sr") as mock_sr:
            mock_sr.Microphone.side_effect = OSError("No Default Input Device Available")
            mock_sr.Recognizer.return_value = MagicMock()
            voice = VoiceEngine()

        self.assertFalse(voice.mic_available)
        self.assertIsNone(voice.microphone)
        self.assertIn("unavailable", (voice.last_audio_error or "").lower())
        self.assertFalse(voice.start_standby_listening(MagicMock(), None))

    def test_listen_prevents_multiple_mic_sessions(self):
        """Calling listen() while standby listener is active pauses standby cleanly and restores it."""
        mgr = AudioManager()
        voice = VoiceEngine(audio_manager=mgr)
        voice.recognizer = MagicMock()
        voice.microphone = MagicMock()
        voice.mic_available = True
        voice.recognizer.recognize_google.return_value = "check weather"

        stop_fn = MagicMock()
        voice.bg_listener_stop_fn = stop_fn
        voice._standby_args = (MagicMock(), None)

        with patch.object(voice, "start_standby_listening") as mock_restart:
            result = voice.listen("Say something", timeout=2)

        self.assertEqual(result, "check weather")
        stop_fn.assert_called_once_with(wait_for_stop=True)
        mock_restart.assert_called_once()
        self.assertFalse(mgr._mic_lock.locked())

    def test_shutdown_releases_resources(self):
        mgr = AudioManager()
        voice = VoiceEngine(audio_manager=mgr)
        stop_fn = MagicMock()
        voice.bg_listener_stop_fn = stop_fn

        voice.shutdown()
        stop_fn.assert_called_once_with(wait_for_stop=True)
        self.assertTrue(mgr._shutdown_event.is_set())


if __name__ == "__main__":
    unittest.main()
