"""Alarm Controller: Thread-safe alarm ringing and termination across macOS, Windows, Linux, and Android."""
import logging
import math
import os
import platform
import shutil
import struct
import subprocess
import threading
import time
import wave
from typing import Optional

try:
    from src.core.config import ALARM_FILE, MAX_ALARM_RING_SECONDS
    from src.platform_util.desktop import is_termux, show_desktop_notification
except ImportError:
    from config import ALARM_FILE, MAX_ALARM_RING_SECONDS
    from desktop_helper import is_termux, show_desktop_notification

logger = logging.getLogger("JadBot.Alarm")

IS_WINDOWS = platform.system() == "Windows"
winsound = None
if IS_WINDOWS:
    try:
        import winsound  # type: ignore
    except ImportError:
        winsound = None


def generate_default_alarm_sound(file_path: str, duration_sec: float = 2.0) -> None:
    """Generates a pulsing alarm tone WAV file using pure standard library."""
    if os.path.exists(file_path):
        return

    os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)

    sample_rate = 44100
    total_frames = int(sample_rate * duration_sec)
    freq1 = 880
    freq2 = 1760

    with wave.open(file_path, "w") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)

        frames = bytearray()
        for i in range(total_frames):
            t = float(i) / sample_rate
            beep_phase = math.floor(t * 4) % 2
            amplitude = (0.5 if beep_phase == 0 else 0.3) * 32767
            freq = freq1 if beep_phase == 0 else freq2
            val = int(amplitude * math.sin(2.0 * math.pi * freq * t))
            frames.extend(struct.pack("<h", val))

        wav_file.writeframes(frames)


class AlarmController:
    """Thread-safe controller for ringing, stopping, and managing alarm playback."""

    def __init__(self, alarm_file: Optional[str] = None):
        self.alarm_file = alarm_file or ALARM_FILE
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self.is_ringing = False
        self._thread: Optional[threading.Thread] = None
        self._active_proc: Optional[subprocess.Popen] = None
        self.is_termux = is_termux()
        self.has_adb = shutil.which("adb") is not None

        generate_default_alarm_sound(self.alarm_file)

    def trigger_android_intent_alarm(self, hour: int = 6, minute: int = 0) -> None:
        """Attempts to launch native Android Clock Alarm via Termux or connected ADB."""
        safe_hour = max(0, min(23, int(hour)))
        safe_minute = max(0, min(59, int(minute)))
        intent_cmd = [
            "am", "start",
            "-a", "android.intent.action.SET_ALARM",
            "--ei", "android.intent.extra.HOUR", str(safe_hour),
            "--ei", "android.intent.extra.MINUTES", str(safe_minute),
            "--ez", "android.intent.extra.SKIP_UI", "true",
        ]

        if self.is_termux:
            try:
                subprocess.run(intent_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                logger.info("[Alarm] Triggered native Android alarm via intent.")
            except Exception:
                pass
        elif self.has_adb:
            try:
                res = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=3)
                lines = [line.strip() for line in res.stdout.strip().splitlines() if line.strip()]
                if len(lines) > 1 and any("\tdevice" in line for line in lines[1:]):
                    subprocess.run(["adb", "shell"] + intent_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                    logger.info("[Alarm] Triggered native Android alarm via ADB.")
            except Exception:
                pass

    def _run_interruptible_cmd(self, cmd: list) -> None:
        """Launches audio playback subprocess and monitors _stop_event so stop_ringing() aborts immediately."""
        proc: Optional[subprocess.Popen] = None
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with self._lock:
                self._active_proc = proc

            while proc.poll() is None:
                if self._stop_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break
                time.sleep(0.1)
        except Exception as e:
            logger.debug("[Alarm Playback Notice]: %s", e)
            time.sleep(0.5)
        finally:
            with self._lock:
                if self._active_proc is proc:
                    self._active_proc = None

    def _ring_loop(self) -> None:
        """Background loop that continuously plays alarm sound until stopped or auto-timed out."""
        logger.info("[Alarm] Alarm ringing started.")
        start_ts = time.monotonic()

        if self.is_termux and shutil.which("termux-volume"):
            try:
                subprocess.run(["termux-volume", "alarm", "15"], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=3)
            except Exception:
                pass

        while not self._stop_event.is_set():
            if time.monotonic() - start_ts >= MAX_ALARM_RING_SECONDS:
                logger.info("[Alarm] Auto-timeout (%ss) reached; silencing alarm.", MAX_ALARM_RING_SECONDS)
                break

            if self.is_termux and shutil.which("termux-media-player"):
                if shutil.which("termux-vibrate"):
                    try:
                        subprocess.run(["termux-vibrate", "-t", "500", "-f"], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=2)
                    except Exception:
                        pass
                self._run_interruptible_cmd(["termux-media-player", "play", self.alarm_file])
                self._stop_event.wait(timeout=2.0)

            elif IS_WINDOWS and winsound:
                try:
                    winsound.PlaySound(self.alarm_file, winsound.SND_FILENAME | winsound.SND_ASYNC)
                    self._stop_event.wait(timeout=2.0)
                except Exception:
                    ps_cmd = "$player = New-Object Media.SoundPlayer $args[0]; $player.PlaySync()"
                    self._run_interruptible_cmd(
                        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd, self.alarm_file]
                    )

            elif shutil.which("afplay"):
                self._run_interruptible_cmd(["afplay", self.alarm_file])

            elif shutil.which("aplay"):
                self._run_interruptible_cmd(["aplay", self.alarm_file])

            elif shutil.which("paplay"):
                self._run_interruptible_cmd(["paplay", self.alarm_file])

            else:
                print("\a", end="", flush=True)
                self._stop_event.wait(timeout=0.5)

        with self._lock:
            self.is_ringing = False

    def start_ringing(self, hour: int = 6, minute: int = 0) -> bool:
        """Starts the alarm ringing safely; prevents duplicate concurrent alarm threads."""
        with self._lock:
            if self.is_ringing and self._thread and self._thread.is_alive():
                logger.debug("[Alarm] Already ringing; ignoring duplicate start_ringing call.")
                return False

            self._stop_event.clear()
            self.is_ringing = True

        show_desktop_notification("🌅 Wake-Up Alarm", "Time to wake up! Say 'Good morning' or dismiss.")
        self.trigger_android_intent_alarm(hour=hour, minute=minute)

        with self._lock:
            if self.is_ringing:
                self._thread = threading.Thread(target=self._ring_loop, daemon=True, name="AlarmRingThread")
                self._thread.start()
        return True

    def stop_ringing(self) -> None:
        """Stops the alarm immediately across all platforms and joins the active ring thread."""
        with self._lock:
            was_ringing = self.is_ringing
            self.is_ringing = False
            self._stop_event.set()
            proc = self._active_proc
            thread = self._thread

        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        if IS_WINDOWS and winsound:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass

        if self.is_termux and shutil.which("termux-media-player"):
            try:
                subprocess.run(["termux-media-player", "stop"], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=3)
            except Exception:
                pass

        if thread and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=2.0)

        if was_ringing:
            logger.info("[Alarm] Alarm has been turned off.")

    def shutdown(self) -> None:
        """Cleanly stops any active alarm playback during application shutdown."""
        self.stop_ringing()


if __name__ == "__main__":
    alarm = AlarmController()
    print("Testing alarm for 3 seconds...")
    alarm.start_ringing()
    time.sleep(3)
    alarm.stop_ringing()
    print("Test finished.")
