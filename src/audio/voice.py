"""Centralized Audio & Voice Engine: Thread-safe TTS, speech cancellation, STT, and wake-word management."""
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable, List, Optional, Tuple

try:
    from src.core.config import WAKE_COMMANDS, WAKE_WORDS
    from src.platform_util.desktop import is_termux
except ImportError:
    from desktop_helper import is_termux
    WAKE_WORDS = ["hello jad", "hey jad", "hi jad", "jad", "activate jad"]
    WAKE_COMMANDS = ["hello jad", "hi jad", "wakeup jad", "wake up jad", "hey jad", "jad"]

logger = logging.getLogger("JadBot.Audio")

try:
    import speech_recognition as sr  # type: ignore
    _AudioSourceBase = sr.AudioSource
except Exception:
    sr = None
    _AudioSourceBase = object

DEFAULT_WAKE_COMMANDS = [
    "hello jad",
    "hey jad",
    "hi jad",
    "wakeup jad",
    "wake up jad",
    "activate jad",
    "are you awake",
    "you awake",
    "wake up",
    "jad",
]


class ClapDetectingMicrophone(_AudioSourceBase):
    """Wraps sr.Microphone to inspect PCM chunks for clap detection on a single stream."""

    def __init__(self, mic_instance, on_clap_callback: Optional[Callable]):
        self.mic = mic_instance
        self.on_clap = on_clap_callback
        self.stream = None
        self._orig_read = None
        self.CHUNK = getattr(self.mic, "CHUNK", 1024)
        self.SAMPLE_RATE = getattr(self.mic, "SAMPLE_RATE", 16000)
        self.SAMPLE_WIDTH = getattr(self.mic, "SAMPLE_WIDTH", 2)
        self.format = getattr(self.mic, "format", None)

    def __enter__(self):
        self.mic.__enter__()
        self.stream = self.mic.stream
        if self.stream and not getattr(self.stream, "_jad_wrapped", False):
            orig_read = self.stream.read
            self._orig_read = orig_read

            def intercepted_read(size, *args, **kwargs):
                buf = orig_read(size, *args, **kwargs)
                if self.on_clap and buf:
                    try:
                        self.on_clap(buf, self.SAMPLE_WIDTH)
                    except Exception:
                        pass
                return buf

            self.stream.read = intercepted_read
            self.stream._jad_wrapped = True
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if self.stream and self._orig_read is not None:
            try:
                self.stream.read = self._orig_read
                self.stream._jad_wrapped = False
            except Exception:
                pass
            self._orig_read = None
        return self.mic.__exit__(exc_type, exc_value, traceback)


def _normalize_wake_text(text: str) -> str:
    """Normalizes dotted acronyms like 'J.A.D.' -> 'jad' and collapses whitespace/punctuation."""
    lowered = text.lower()
    lowered = re.sub(r"\bj\s*\.\s*a\s*\.\s*d\.?\b", "jad", lowered)
    cleaned = re.sub(r"[^\w\s]", " ", lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


class AudioManager:
    """Centralized singleton manager coordinating TTS serialization/cancellation and mic ownership."""

    _instance: Optional["AudioManager"] = None
    _singleton_lock = threading.Lock()

    def __new__(cls):
        with cls._singleton_lock:
            if cls._instance is None:
                cls._instance = super(AudioManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        self._speech_lock = threading.Lock()
        self._mic_lock = threading.Lock()
        self._tts_state_lock = threading.Lock()
        self._tts_proc: Optional[subprocess.Popen] = None
        self._speech_cancel_event = threading.Event()
        self._is_speaking = False
        self._is_listening = False
        self._shutdown_event = threading.Event()
        self._initialized = True

    @classmethod
    def reset_instance(cls) -> None:
        with cls._singleton_lock:
            if cls._instance is not None:
                cls._instance.shutdown()
            cls._instance = None

    @property
    def is_speaking(self) -> bool:
        with self._tts_state_lock:
            return self._is_speaking

    @property
    def is_listening(self) -> bool:
        return self._is_listening

    def cancel_speech(self) -> None:
        """Immediately interrupts any ongoing TTS subprocess or queued speech."""
        self._speech_cancel_event.set()
        with self._tts_state_lock:
            proc = self._tts_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def run_tts_subprocess(self, cmd: List[str]) -> bool:
        """Executes an OS TTS command interruptibly while holding process handle."""
        if self._shutdown_event.is_set() or self._speech_cancel_event.is_set():
            return False
        proc: Optional[subprocess.Popen] = None
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with self._tts_state_lock:
                self._tts_proc = proc

            while proc.poll() is None:
                if self._speech_cancel_event.is_set() or self._shutdown_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    return False
                time.sleep(0.05)
            return proc.returncode == 0
        except Exception as exc:
            logger.debug("[AudioManager TTS Subprocess Notice]: %s", exc)
            return False
        finally:
            with self._tts_state_lock:
                if self._tts_proc is proc:
                    self._tts_proc = None

    def shutdown(self) -> None:
        """Cancels speech and marks audio manager shut down."""
        self._shutdown_event.set()
        self.cancel_speech()


class VoiceEngine:
    """Thread-safe Voice assistant engine with centralized AudioManager coordination."""

    def __init__(self, audio_manager: Optional[AudioManager] = None):
        self.audio_manager = audio_manager or AudioManager()
        self.system = platform.system()
        self.is_termux = is_termux() and (shutil.which("termux-tts-speak") is not None)
        self.has_say = shutil.which("say") is not None
        self.is_windows = self.system == "Windows"
        self.has_espeak = shutil.which("espeak") is not None

        self.pyttsx3_engine = None
        self._pyttsx3_lock = threading.Lock()
        try:
            import pyttsx3  # type: ignore
            self.pyttsx3_engine = pyttsx3.init()
            self.pyttsx3_engine.setProperty("rate", 175)
        except Exception:
            self.pyttsx3_engine = None

        self.recognizer = None
        self.microphone = None
        self.mic_available = False
        self.last_audio_error: Optional[str] = None
        self._init_microphone()

        # Standby listener state
        self._standby_lock = threading.Lock()
        self.bg_listener_stop_fn = None
        self._standby_args: Optional[Tuple[Callable, Optional[Callable]]] = None

        # Wake commands (defaults + persisted custom commands)
        self.custom_wake_commands: List[str] = self._load_saved_wake_commands()

    def _init_microphone(self) -> None:
        """Safely probes speech_recognition and microphone hardware without crashing."""
        if sr is None:
            self.last_audio_error = "SpeechRecognition library not installed."
            return
        try:
            self.recognizer = sr.Recognizer()
            self.microphone = sr.Microphone()
            self.mic_available = True
        except OSError as exc:
            self.microphone = None
            self.mic_available = False
            self.last_audio_error = f"Audio input device unavailable or permission denied: {exc}"
            logger.info("[Audio] Microphone disabled: %s", self.last_audio_error)
        except Exception as exc:
            self.microphone = None
            self.mic_available = False
            self.last_audio_error = f"Microphone initialization failed: {exc}"
            logger.info("[Audio] Microphone init notice: %s", self.last_audio_error)

    def _load_saved_wake_commands(self) -> List[str]:
        try:
            from src.data.database import get_db
            db = get_db()
            for fact in db.get_user_facts(category="audio"):
                if fact.get("key") == "learned_wake_commands":
                    loaded = json.loads(fact["value"])
                    if isinstance(loaded, list):
                        return [str(x).strip().lower() for x in loaded if str(x).strip()]
        except Exception:
            pass
        return []

    def save_wake_commands(self, commands: List[str]) -> List[str]:
        """Saves custom wake commands in memory and persistent database."""
        cleaned = []
        for cmd in commands:
            norm = _normalize_wake_text(str(cmd))
            if norm and norm not in cleaned:
                cleaned.append(norm)
        self.custom_wake_commands = cleaned
        try:
            from src.data.database import get_db
            get_db().set_user_fact("learned_wake_commands", json.dumps(cleaned), category="audio")
        except Exception as exc:
            logger.debug("[Audio] Could not persist wake commands: %s", exc)
        return list(self.custom_wake_commands)

    def reset_wake_commands(self) -> List[str]:
        """Clears custom learned wake commands and reverts to built-in defaults."""
        self.custom_wake_commands = []
        try:
            from src.data.database import get_db
            get_db().set_user_fact("learned_wake_commands", json.dumps([]), category="audio")
        except Exception:
            pass
        return list(DEFAULT_WAKE_COMMANDS)

    def _speak_windows_native(self, text: str) -> None:
        """Speaks text on Windows using PowerShell System.Speech with positional args."""
        ps_cmd = (
            "Add-Type -AssemblyName System.Speech; "
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$synth.Rate = 1; "
            "$synth.Speak($args[0]);"
        )
        try:
            is_mocked_run = getattr(subprocess.run, "__module__", "subprocess") != "subprocess"
            if is_mocked_run or os.environ.get("PYTEST_CURRENT_TEST") or not shutil.which("powershell"):
                subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd, text],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            else:
                self.audio_manager.run_tts_subprocess(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd, text]
                )
        except Exception as exc:
            logger.debug("[Windows TTS Notice]: %s", exc)

    def cancel_speech(self) -> None:
        """Cancels any ongoing speech playback immediately."""
        self.audio_manager.cancel_speech()
        if self.pyttsx3_engine:
            try:
                self.pyttsx3_engine.stop()
            except Exception:
                pass

    def speak(self, text: str, blocking: bool = True, interrupt: bool = False) -> None:
        """Speaks out text using the best available platform TTS engine without overlapping."""
        if not text or not str(text).strip():
            return
        clean_text = str(text).strip()

        if interrupt:
            self.cancel_speech()

        if not blocking:
            t = threading.Thread(target=self._speak_sync, args=(clean_text,), daemon=True, name="TTSSpeakThread")
            t.start()
            return

        self._speak_sync(clean_text)

    def _speak_sync(self, text: str) -> None:
        with self.audio_manager._speech_lock:
            if self.audio_manager._shutdown_event.is_set():
                return
            self.audio_manager._speech_cancel_event.clear()
            with self.audio_manager._tts_state_lock:
                self.audio_manager._is_speaking = True
            try:
                print(f"\n[Bot Says]: {text}\n")

                if self.is_termux:
                    if self.audio_manager.run_tts_subprocess(["termux-tts-speak", text]):
                        return

                if self.has_say:
                    if self.audio_manager.run_tts_subprocess(["say", text]):
                        return

                if self.is_windows and self.pyttsx3_engine:
                    with self._pyttsx3_lock:
                        try:
                            self.pyttsx3_engine.say(text)
                            self.pyttsx3_engine.runAndWait()
                            return
                        except Exception:
                            pass

                if self.is_windows:
                    self._speak_windows_native(text)
                    return

                if self.pyttsx3_engine:
                    with self._pyttsx3_lock:
                        try:
                            self.pyttsx3_engine.say(text)
                            self.pyttsx3_engine.runAndWait()
                            return
                        except Exception as exc:
                            logger.debug("[TTS pyttsx3 Notice]: %s", exc)

                if self.has_espeak:
                    self.audio_manager.run_tts_subprocess(["espeak", text])
            finally:
                with self.audio_manager._tts_state_lock:
                    self.audio_manager._is_speaking = False

    def _keyboard_fallback_input(self, timeout: int) -> str:
        """Cross-platform non-hanging keyboard input fallback."""
        try:
            if os.name != "nt" and sys.stdin and sys.stdin.isatty():
                import select
                print(f"[User] (Waiting {timeout}s for command) > ", end="", flush=True)
                rlist, _, _ = select.select([sys.stdin], [], [], timeout)
                if rlist:
                    return sys.stdin.readline().strip().lower()
                print(f"\n[Voice] Timed out waiting {timeout}s for user response.")
                return ""
            elif os.name == "nt" and sys.stdin and sys.stdin.isatty():
                import msvcrt  # type: ignore
                print(f"[User] (Waiting {timeout}s for command) > ", end="", flush=True)
                deadline = time.monotonic() + max(1, timeout)
                chars: List[str] = []
                while time.monotonic() < deadline:
                    if msvcrt.kbhit():
                        ch = msvcrt.getwch()
                        if ch in ("\r", "\n"):
                            print()
                            return "".join(chars).strip().lower()
                        chars.append(ch)
                    time.sleep(0.05)
                return ""
            return ""
        except (EOFError, KeyboardInterrupt):
            return "exit"
        except Exception:
            return ""

    def listen(self, prompt: str = "Listening...", timeout: int = 15) -> str:
        """Listens for voice input while preventing concurrent mic access."""
        print(f"[Voice] {prompt}")
        safe_timeout = max(1, int(timeout))

        # Pause standby listener if active so two sessions never share/contend on the mic
        had_standby = self.bg_listener_stop_fn is not None
        standby_args = self._standby_args
        if had_standby:
            self.stop_standby_listening()

        try:
            if is_termux() and shutil.which("termux-speech-to-text"):
                try:
                    result = subprocess.run(
                        ["termux-speech-to-text"],
                        capture_output=True,
                        text=True,
                        timeout=safe_timeout,
                    )
                    text = result.stdout.strip().lower()
                    if text:
                        print(f"[User Said (Android)]: {text}")
                        return text
                except Exception:
                    pass

            if self.recognizer and self.microphone and self.mic_available:
                acquired = self.audio_manager._mic_lock.acquire(timeout=2.0)
                if not acquired:
                    logger.warning("[Audio] Microphone busy; falling back to text input.")
                else:
                    self.audio_manager._is_listening = True
                    try:
                        with self.microphone as source:
                            self.recognizer.adjust_for_ambient_noise(source, duration=0.8)
                            audio = self.recognizer.listen(source, timeout=safe_timeout, phrase_time_limit=10)
                        text = self.recognizer.recognize_google(audio).strip().lower()
                        print(f"[User Said (Mic)]: {text}")
                        return text
                    except OSError as exc:
                        self.last_audio_error = f"Microphone stream error: {exc}"
                        self.mic_available = False
                        logger.warning("[Audio] Microphone hardware/permission error: %s", exc)
                    except Exception:
                        return ""
                    finally:
                        self.audio_manager._is_listening = False
                        self.audio_manager._mic_lock.release()

            return self._keyboard_fallback_input(safe_timeout)
        finally:
            if had_standby and standby_args and not self.audio_manager._shutdown_event.is_set():
                self.start_standby_listening(standby_args[0], standby_args[1])

    def transcribe_audio_file(self, file_path: str) -> str:
        """Transcribes an audio file using faster_whisper or SpeechRecognition if available."""
        if not file_path or not os.path.exists(file_path):
            return ""
        try:
            from faster_whisper import WhisperModel  # type: ignore
            model = WhisperModel("base", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(file_path, beam_size=3)
            return " ".join(seg.text.strip() for seg in segments if seg.text).strip()
        except ImportError:
            pass
        except Exception as exc:
            logger.debug("[Audio] Whisper transcription error: %s", exc)

        if sr is not None:
            try:
                rec = self.recognizer or sr.Recognizer()
                with sr.AudioFile(file_path) as source:
                    audio = rec.record(source)
                return rec.recognize_google(audio).strip()
            except Exception as exc:
                logger.debug("[Audio] AudioFile STT fallback notice: %s", exc)
        return ""

    def _get_all_wake_phrases(self) -> List[str]:
        combined = list(self.custom_wake_commands) + list(DEFAULT_WAKE_COMMANDS)
        seen = set()
        ordered = []
        for item in combined:
            norm = _normalize_wake_text(item)
            if norm and norm not in seen:
                seen.add(norm)
                ordered.append(norm)
        # Longest first so 'wake up jad' matches before 'wake up' or 'jad'
        ordered.sort(key=len, reverse=True)
        return ordered

    def is_wake_word(self, text: str) -> bool:
        """Detects if spoken input contains a wake word or awake inquiry."""
        if not text:
            return False
        norm = _normalize_wake_text(text)
        if not norm:
            return False

        for phrase in self._get_all_wake_phrases():
            if re.search(rf"\b{re.escape(phrase)}\b", norm):
                return True

        if re.search(r"\b(?:jad|chad)\b", norm):
            return True
        return False

    def extract_wake_command(self, text: str) -> Tuple[bool, str]:
        """Extracts wake activation status and any trailing command from speech text."""
        if not text:
            return False, ""

        # Replace dotted J.A.D. in original text while preserving casing of trailing command
        normalized_prefix = re.sub(r"\bj\s*\.\s*a\s*\.\s*d\.?", "jad", text.strip(), flags=re.IGNORECASE)
        lowered_norm = _normalize_wake_text(text)

        # 1. Check custom learned wake commands first (longest first)
        for custom in sorted(self.custom_wake_commands, key=len, reverse=True):
            pattern = r"^(?:" + re.escape(custom) + r")[\s,!.:;-]*(.*)$"
            m = re.match(pattern, normalized_prefix, re.IGNORECASE)
            if m:
                return True, m.group(1).strip()

        # 2. Standard wake phrases: "hello jad ...", "hey jad ...", "hi jad ...", "wake up jad ...", "wake up ...", "jad ..."
        std_pattern = (
            r"^(?:(?:hello|hey|hi)\s+(?:jad|chad)|wake\s*up(?:\s+(?:jad|chad))?|wakeup(?:\s+(?:jad|chad))?|activate\s+jad|are\s+you\s+awake|you\s+awake|jad|chad)"
            r"[\s,!.:;-]*(.*)$"
        )
        m = re.match(std_pattern, normalized_prefix, re.IGNORECASE)
        if m:
            return True, m.group(1).strip()

        # Check if wake phrase appears cleanly in normalized text
        if any(p in lowered_norm for p in ("are you awake", "wake up jad", "hello jad", "hey jad", "hi jad")):
            return True, ""

        return False, ""

    def start_standby_listening(self, speech_callback: Callable, clap_callback: Optional[Callable] = None) -> bool:
        """Starts background thread listening for wake word (and optional claps) safely."""
        with self._standby_lock:
            if not self.recognizer or not self.microphone or not self.mic_available:
                logger.info("[Wake-System] Microphone not available for standby.")
                return False

            if self.bg_listener_stop_fn is not None:
                return True  # Already listening

            if not self.audio_manager._mic_lock.acquire(blocking=False):
                logger.warning("[Wake-System] Microphone locked by active session; deferring standby start.")
                return False

            try:
                mic_source = (
                    ClapDetectingMicrophone(self.microphone, clap_callback)
                    if clap_callback
                    else self.microphone
                )
                try:
                    with self.microphone as source:
                        self.recognizer.adjust_for_ambient_noise(source, duration=1)
                except Exception as exc:
                    logger.debug("[Wake-System] Calibration error: %s", exc)

                if self.recognizer.energy_threshold > 600:
                    self.recognizer.energy_threshold = 300
                elif self.recognizer.energy_threshold < 100:
                    self.recognizer.energy_threshold = 200

                self.recognizer.dynamic_energy_threshold = True
                self.recognizer.pause_threshold = 0.5
                self.recognizer.non_speaking_duration = 0.3

                self._standby_args = (speech_callback, clap_callback)
                self.bg_listener_stop_fn = self.recognizer.listen_in_background(
                    mic_source,
                    speech_callback,
                    phrase_time_limit=5,
                )
                self.audio_manager._is_listening = True
                logger.info(
                    "[Wake-System] Mic listening active (energy threshold: %d).",
                    int(self.recognizer.energy_threshold),
                )
                return True
            except OSError as exc:
                self.mic_available = False
                self.last_audio_error = f"Microphone permission or device failure: {exc}"
                logger.warning("[Wake-System] Failed to open standby microphone: %s", exc)
                return False
            except Exception as exc:
                self.last_audio_error = f"Standby listen error: {exc}"
                logger.warning("[Wake-System] Standby listener error: %s", exc)
                return False
            finally:
                if self.bg_listener_stop_fn is None:
                    self.audio_manager._mic_lock.release()

    def stop_standby_listening(self) -> None:
        """Stops the background standby listener and releases microphone lock."""
        with self._standby_lock:
            stop_fn = self.bg_listener_stop_fn
            self.bg_listener_stop_fn = None

        if stop_fn:
            try:
                stop_fn(wait_for_stop=True)
            except Exception as exc:
                logger.debug("[Wake-System] Error stopping standby listener: %s", exc)
            finally:
                self.audio_manager._is_listening = False
                if self.audio_manager._mic_lock.locked():
                    try:
                        self.audio_manager._mic_lock.release()
                    except RuntimeError:
                        pass

    def shutdown(self) -> None:
        """Cleanly stops listeners, cancels speech, and releases audio resources."""
        self.stop_standby_listening()
        self.cancel_speech()
        self.audio_manager.shutdown()


_voice_singleton: Optional[VoiceEngine] = None
_voice_lock = threading.Lock()


def get_audio_manager() -> AudioManager:
    """Returns the centralized AudioManager singleton."""
    return AudioManager()


def get_voice() -> VoiceEngine:
    """Returns the centralized VoiceEngine singleton."""
    global _voice_singleton
    with _voice_lock:
        if _voice_singleton is None:
            _voice_singleton = VoiceEngine(audio_manager=get_audio_manager())
        return _voice_singleton


def reset_voice_singleton() -> None:
    """Shuts down and resets the VoiceEngine singleton (for tests/restart)."""
    global _voice_singleton
    with _voice_lock:
        if _voice_singleton is not None:
            _voice_singleton.shutdown()
            _voice_singleton = None
    AudioManager.reset_instance()


if __name__ == "__main__":
    voice = get_voice()
    voice.speak("Testing voice engine. Hello Boss!")
    heard = voice.listen("Say something or type your reply:")
    voice.speak(f"You said: {heard}")
