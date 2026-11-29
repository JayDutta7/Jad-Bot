"""Desktop Helper: Cross-platform OS detection, desktop notifications, sleep prevention, and safe system utilities."""
import ctypes
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
from typing import Optional

logger = logging.getLogger("JadBot.Desktop")


def is_termux() -> bool:
    """Checks if currently running in Android Termux environment."""
    return (
        "com.termux" in os.environ.get("PREFIX", "")
        or shutil.which("termux-api") is not None
        or shutil.which("termux-media-player") is not None
    )


def get_platform_name() -> str:
    """Returns a friendly description of the host platform."""
    if is_termux():
        return "Android (Termux)"
    system = platform.system()
    if system == "Darwin":
        mac_ver = platform.mac_ver()[0]
        return f"macOS Desktop (Version {mac_ver})" if mac_ver else "macOS Desktop"
    elif system == "Windows":
        win_ver = platform.version()
        return f"Windows Desktop (Build {win_ver})"
    elif system == "Linux":
        return "Linux Desktop / Server"
    return f"{system} OS"


def set_terminal_title(title: str) -> None:
    """Sets the terminal window title securely without invoking a shell or ANSI escape injection."""
    try:
        clean_title = re.sub(r"[\r\n\x00-\x1f\x7f]", "", str(title or ""))[:256]

        if platform.system() == "Windows":
            windll = getattr(ctypes, "windll", None)
            if windll and hasattr(windll.kernel32, "SetConsoleTitleW"):
                windll.kernel32.SetConsoleTitleW(clean_title)
                return

        if sys.stdout and hasattr(sys.stdout, "write"):
            sys.stdout.write(f"\033]0;{clean_title}\007")
            sys.stdout.flush()
    except Exception:
        pass


def show_desktop_notification(title: str, message: str) -> None:
    """Displays a native desktop banner/toast notification using safe argument binding and timeouts."""
    try:
        clean_title = re.sub(r"[\x00-\x1f\x7f]", "", str(title or ""))[:128]
        clean_msg = re.sub(r"[\x00-\x1f\x7f]", "", str(message or ""))[:256]

        if is_termux() and shutil.which("termux-notification"):
            subprocess.run(
                ["termux-notification", "--title", clean_title, "--content", clean_msg, "--priority", "high"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=5,
            )
            return

        system = platform.system()

        if system == "Darwin" and shutil.which("osascript"):
            script = (
                "on run argv\n"
                "  display notification (item 2 of argv) with title (item 1 of argv) sound name \"Glass\"\n"
                "end run"
            )
            subprocess.run(
                ["osascript", "-e", script, clean_title, clean_msg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=5,
            )
            return

        if system == "Windows":
            ps_script = (
                "[void] [System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms'); "
                "$notify = New-Object System.Windows.Forms.NotifyIcon; "
                "$notify.Icon = [System.Drawing.SystemIcons]::Information; "
                "$notify.BalloonTipTitle = $args[0]; "
                "$notify.BalloonTipText = $args[1]; "
                "$notify.Visible = $True; "
                "$notify.ShowBalloonTip(10000); "
                "Start-Sleep -Milliseconds 800; "
                "$notify.Dispose();"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script, clean_title, clean_msg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=8,
            )
            return

        if system == "Linux" and shutil.which("notify-send"):
            subprocess.run(
                ["notify-send", "-u", "critical", clean_title, clean_msg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=5,
            )
            return
    except Exception:
        pass


class DesktopSleepPreventer:
    """Prevents desktop (macOS / Windows / Android) from sleeping while waiting on schedules."""

    def __init__(self):
        self._caffeinate_proc: Optional[subprocess.Popen] = None
        self._is_active = False

    def activate(self) -> None:
        """Activates wake lock / sleep prevention."""
        if self._is_active:
            return

        try:
            if is_termux() and shutil.which("termux-wake-lock"):
                subprocess.run(["termux-wake-lock"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                self._is_active = True
                logger.info("[WakeLock] Android Termux wake-lock active.")
                return

            system = platform.system()

            if system == "Darwin" and shutil.which("caffeinate"):
                pid = str(os.getpid())
                self._caffeinate_proc = subprocess.Popen(
                    ["caffeinate", "-dimsu", "-w", pid],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self._is_active = True
                logger.info("[WakeLock] macOS caffeinate active.")
                return

            if system == "Windows":
                windll = getattr(ctypes, "windll", None)
                if windll:
                    ES_CONTINUOUS = 0x80000000
                    ES_SYSTEM_REQUIRED = 0x00000001
                    ES_DISPLAY_REQUIRED = 0x00000002
                    windll.kernel32.SetThreadExecutionState(
                        ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
                    )
                    self._is_active = True
                    print("[WakeLock] Windows SetThreadExecutionState active (prevents PC sleep overnight).")
                    return
        except Exception as exc:
            logger.debug("[WakeLock Notice]: %s", exc)

    def deactivate(self) -> None:
        """Deactivates sleep prevention and cleanly reaps child processes."""
        if not self._is_active:
            return

        try:
            if is_termux() and shutil.which("termux-wake-unlock"):
                subprocess.run(["termux-wake-unlock"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)

            if self._caffeinate_proc:
                proc = self._caffeinate_proc
                self._caffeinate_proc = None
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass

            if platform.system() == "Windows":
                windll = getattr(ctypes, "windll", None)
                if windll:
                    ES_CONTINUOUS = 0x80000000
                    windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        except Exception:
            pass
        finally:
            self._is_active = False
            print("[WakeLock] Desktop power management restored to normal.")
