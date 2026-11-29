import os
import platform
import re
import shutil
import subprocess
import sys
import threading

try:
    from src.core.config import WAKE_WORDS
    from src.platform_util.desktop import is_termux
except ImportError:
    from desktop_helper import is_termux
    WAKE_WORDS = ["hello jad", "hey jad", "hi jad", "jad", "activate jad"]


try:
    import speech_recognition as sr
    _AudioSourceBase = sr.AudioSource
except Exception:
    sr = None
    _AudioSourceBase = object


# [WAKE-SYSTEM] Custom Microphone wrapper to detect claps on the same stream
class ClapDetectingMicrophone(_AudioSourceBase):
    """Wraps sr.Microphone to compute RMS amplitude of chunks for clap detection without opening a second stream."""
    def __init__(self, mic_instance, on_clap_callback):
        self.mic = mic_instance
        self.on_clap = on_clap_callback
        
        # AudioSource attributes required by speech_recognition
        self.stream = None
        self.CHUNK = getattr(self.mic, "CHUNK", 1024)
        self.SAMPLE_RATE = getattr(self.mic, "SAMPLE_RATE", 16000)
        self.SAMPLE_WIDTH = getattr(self.mic, "SAMPLE_WIDTH", 2)
        self.format = getattr(self.mic, "format", None)
        
    def __enter__(self):
        self.mic.__enter__()
        self.stream = self.mic.stream
        if self.stream and not getattr(self.stream, "_jad_wrapped", False):
            orig_read = self.stream.read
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
        return self.mic.__exit__(exc_type, exc_value, traceback)



class VoiceEngine:
    """Voice assistant engine supporting native macOS (say), Windows (PowerShell/SAPI), pyttsx3, and Termux API."""

    def __init__(self):
        self.system = platform.system()
        self.is_termux = is_termux() and (shutil.which("termux-tts-speak") is not None)
        self.has_say = shutil.which("say") is not None  # macOS built-in TTS
        self.is_windows = self.system == "Windows"
        self.has_espeak = shutil.which("espeak") is not None

        # Check for pyttsx3 cross-platform offline TTS
        self.pyttsx3_engine = None
        try:
            import pyttsx3
            self.pyttsx3_engine = pyttsx3.init()
            self.pyttsx3_engine.setProperty('rate', 175)
        except Exception:
            pass

        # Check for speech_recognition module and microphone
        self.recognizer = None
        self.microphone = None
        try:
            import speech_recognition as sr
            self.recognizer = sr.Recognizer()
            self.microphone = sr.Microphone()
        except Exception:
            pass

        # [WAKE-SYSTEM] State properties
        self.bg_listener_stop_fn = None



    def _speak_windows_native(self, text: str):
        """
        Speaks text on Windows using built-in PowerShell System.Speech.
        Hardened: Text is passed as a positional argument ($args[0]) rather than string-interpolated.
        """
        ps_cmd = (
            "Add-Type -AssemblyName System.Speech; "
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$synth.Rate = 1; "
            "$synth.Speak($args[0]);"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd, text],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False
            )
        except Exception as e:
            print(f"[Windows TTS Notice]: {e}")

    def speak(self, text: str, blocking: bool = True):
        """Speaks out the given text using the best available platform TTS engine."""
        if not blocking:
            t = threading.Thread(target=self.speak, args=(text, True), daemon=True)
            t.start()
            return

        print(f"\n[Bot Says]: {text}\n")

        # 1. Android Termux TTS
        if self.is_termux:
            try:
                subprocess.run(["termux-tts-speak", text], check=True)
                return
            except Exception as e:
                print(f"[TTS Error in Termux]: {e}")

        # 2. macOS native 'say' command (highest fidelity on Mac, zero dependencies)
        if self.has_say:
            try:
                subprocess.run(["say", text], check=True)
                return
            except Exception as e:
                print(f"[TTS Error in macOS]: {e}")

        # 3. Windows pyttsx3 (fast offline SAPI5)
        if self.is_windows and self.pyttsx3_engine:
            try:
                self.pyttsx3_engine.say(text)
                self.pyttsx3_engine.runAndWait()
                return
            except Exception:
                pass

        # 4. Windows native PowerShell SpeechSynthesizer (built into Windows 10/11)
        if self.is_windows:
            self._speak_windows_native(text)
            return

        # 5. Linux / Other pyttsx3 engine
        if self.pyttsx3_engine:
            try:
                self.pyttsx3_engine.say(text)
                self.pyttsx3_engine.runAndWait()
                return
            except Exception as e:
                print(f"[TTS Error in pyttsx3]: {e}")

        # 6. Linux espeak fallback
        if self.has_espeak:
            try:
                subprocess.run(["espeak", text], check=True)
                return
            except Exception as e:
                print(f"[TTS Error in espeak]: {e}")

    def listen(self, prompt: str = "Listening...", timeout: int = 15) -> str:
        """
        Listens to user voice input via microphone or Termux STT with a timeout (default: 15s).
        Falls back seamlessly to keyboard input on desktop if microphone is not available.
        Returns empty string '' if no user response within timeout.
        """
        print(f"[Voice] {prompt}")

        # 1. Android Termux Speech-to-Text
        if is_termux() and shutil.which("termux-speech-to-text"):
            try:
                result = subprocess.run(
                    ["termux-speech-to-text"],
                    capture_output=True,
                    text=True,
                    timeout=timeout
                )
                text = result.stdout.strip().lower()
                if text:
                    print(f"[User Said (Android)]: {text}")
                    return text
            except Exception:
                pass

        # 2. Python SpeechRecognition (Microphone on Desktop Mac / Windows)
        if self.recognizer and self.microphone:
            try:
                with self.microphone as source:
                    self.recognizer.adjust_for_ambient_noise(source, duration=0.8)
                    audio = self.recognizer.listen(source, timeout=timeout, phrase_time_limit=10)
                text = self.recognizer.recognize_google(audio).strip().lower()
                print(f"[User Said (Mic)]: {text}")
                return text
            except Exception:
                return ""

        # 3. Interactive keyboard input fallback with timeout
        try:
            import select
            if sys.stdin.isatty():
                print(f"[User] (Waiting {timeout}s for command) > ", end="", flush=True)
                rlist, _, _ = select.select([sys.stdin], [], [], timeout)
                if rlist:
                    return sys.stdin.readline().strip().lower()
                else:
                    print(f"\n[Voice] Timed out waiting {timeout}s for user response.")
                    return ""
            else:
                text = input("[You] > ").strip().lower()
                return text
        except (EOFError, KeyboardInterrupt):
            return "exit"
        except Exception:
            return ""

    def is_wake_word(self, text: str) -> bool:
        """
        Detects if user spoken input contains a wake word or awake inquiry.
        """
        if not text:
            return False
        cleaned = text.strip().lower()
        # Multi-word wake phrases
        wake_phrases = [
            "hello jad", "hey jad", "hi jad", "activate jad", "hello chad", "hey chad",
            "are you awake", "you awake", "wake up", "wake up jad", "jad are you awake",
            "awake"
        ]
        for phrase in wake_phrases:
            if phrase in cleaned:
                return True
        # Standalone word boundary match for 'jad'
        if re.search(r'\b(?:jad|chad)\b', cleaned):
            return True
        return False

    def extract_wake_command(self, text: str):
        """Extracts wake activation and any trailing command from speech text."""
        if not text:
            return False, ""
        cleaned = text.strip()
        match = re.search(r'^(?:hello\s+|hey\s+|hi\s+)?(?:jad|chad)\s*(.*)$', cleaned, re.IGNORECASE)
        if match:
            cmd = match.group(1).strip()
            return True, cmd
        return False, ""

    # [WAKE-SYSTEM] 
    def start_standby_listening(self, speech_callback, clap_callback):
        """Starts background thread listening for wake word and claps on a single stream."""
        if not self.recognizer or not self.microphone:
            print("[Wake-System] Microphone not available for standby.")
            return

        if self.bg_listener_stop_fn is not None:
            return # Already listening

        # Choose mic source (direct microphone if clap callback is None, wrapped otherwise)
        mic_source = ClapDetectingMicrophone(self.microphone, clap_callback) if clap_callback else self.microphone
        
        # Calibrate ambient noise
        try:
            with self.microphone as source:
                self.recognizer.adjust_for_ambient_noise(source, duration=1)
        except Exception as e:
            print(f"[Wake-System] Calibration error: {e}")

        # Clamp energy threshold so normal speaking voice reliably triggers
        if self.recognizer.energy_threshold > 600:
            self.recognizer.energy_threshold = 300
        elif self.recognizer.energy_threshold < 100:
            self.recognizer.energy_threshold = 200

        self.recognizer.dynamic_energy_threshold = True
        self.recognizer.pause_threshold = 0.5
        self.recognizer.non_speaking_duration = 0.3

        print(f"[Wake-System] Mic listening active (energy threshold: {int(self.recognizer.energy_threshold)}).", flush=True)

        # listen_in_background spawns a daemon thread with phrase_time_limit
        self.bg_listener_stop_fn = self.recognizer.listen_in_background(
            mic_source,
            speech_callback,
            phrase_time_limit=5
        )


    def stop_standby_listening(self):
        """Stops the background standby listener."""
        if self.bg_listener_stop_fn:
            self.bg_listener_stop_fn(wait_for_stop=True)
            self.bg_listener_stop_fn = None


if __name__ == "__main__":
    voice = VoiceEngine()
    voice.speak("Testing voice engine. Hello Boss!")
    heard = voice.listen("Say something or type your reply:")
    voice.speak(f"You said: {heard}")
