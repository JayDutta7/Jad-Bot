import os
import sys
import time
import threading
import pyaudio
import numpy as np
import speech_recognition as sr
import re

# Ensure project root is on sys.path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.bot import WakeUpBot

# ==============================================================================
# CONFIGURATION
# ==============================================================================
WAKE_PHRASE = "hey hero, wake up"
CLAP_COUNT = 3
CLAP_THRESHOLD = 2000     # Default threshold (will be auto-calibrated)
CLAP_MIN_GAP = 0.15       # Minimum seconds between claps
CLAP_WINDOW = 2.0         # Seconds to wait for all claps
CLAP_CONFIRM_DELAY = 0.8  # Seconds of silence to wait after the last clap
INACTIVITY_TIMEOUT = 60   # Seconds of inactivity before returning to STANDBY

CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000
# ==============================================================================

class StandbySystem:
    def __init__(self):
        self.state = "STANDBY"
        self.bot = WakeUpBot()
        self.running = True
        
        # Audio
        self.pa = pyaudio.PyAudio()
        self.mic = sr.Microphone()
        self.recognizer = sr.Recognizer()
        
        self.clap_threshold = CLAP_THRESHOLD
        
        # Thread handles
        self.clap_thread = None
        self.stop_listening_bg = None
        
    def calibrate_ambient_noise(self):
        print("\n[System] Calibrating microphone for 3 seconds. Please remain quiet...")
        try:
            with self.mic as source:
                self.recognizer.adjust_for_ambient_noise(source, duration=3)
            # Approximate the energy threshold to set clap threshold
            # Claps are loud transient spikes. We set the clap threshold significantly higher than ambient noise.
            ambient = self.recognizer.energy_threshold
            self.clap_threshold = max(2000, ambient * 3)
            print(f"[System] Calibration complete. Clap threshold set to: {self.clap_threshold:.0f}")
        except Exception as e:
            print(f"[Error] Microphone calibration failed: {e}")
            print(f"[System] Using default clap threshold: {self.clap_threshold}")

    def wake_word_callback(self, recognizer, audio):
        """Callback for background speech recognition."""
        if self.state != "STANDBY":
            return
            
        try:
            # We use recognize_google for quick general STT
            text = recognizer.recognize_google(audio).lower().strip()
            # Remove punctuation for case-insensitive, punctuation-ignored match
            cleaned = re.sub(r'[^\w\s]', '', text)
            
            # Allow small variations like "hey hero wake up"
            target = re.sub(r'[^\w\s]', '', WAKE_PHRASE.lower())
            
            if target in cleaned:
                print(f"\n[WakeWord] Detected phrase: '{text}'")
                self.trigger_wake()
        except sr.UnknownValueError:
            # Speech was unintelligible
            pass
        except sr.RequestError as e:
            print(f"[WakeWord] API unavailable: {e}")
        except Exception:
            pass

    def start_wake_word_detector(self):
        """Runs the speech recognition in a background thread provided by SpeechRecognition."""
        # listen_in_background spawns a thread and continuously listens
        self.stop_listening_bg = self.recognizer.listen_in_background(self.mic, self.wake_word_callback)

    def clap_detector_loop(self):
        """Thread loop that detects claps using raw PyAudio stream."""
        try:
            stream = self.pa.open(format=FORMAT,
                                  channels=CHANNELS,
                                  rate=RATE,
                                  input=True,
                                  frames_per_buffer=CHUNK)
        except Exception as e:
            print(f"[Error] Could not open PyAudio stream for clap detection: {e}")
            return

        claps = []
        
        while self.running:
            if self.state != "STANDBY":
                time.sleep(0.5)
                # Reset clap history if we leave standby
                claps = []
                continue

            try:
                data = stream.read(CHUNK, exception_on_overflow=False)
                audio_data = np.frombuffer(data, dtype=np.int16)
                peak = np.max(np.abs(audio_data))
                
                now = time.time()
                
                # Check for transient spike above threshold
                if peak > self.clap_threshold:
                    if not claps or (now - claps[-1]) > CLAP_MIN_GAP:
                        # Only add if it fits within the window from the first clap
                        if claps and (now - claps[0]) > CLAP_WINDOW:
                            # Start a new sequence if this clap exceeds the window
                            claps = [now]
                        else:
                            claps.append(now)
                
                # If we have any claps, check if enough time has passed since the last one to confirm
                if len(claps) > 0 and (now - claps[-1]) > CLAP_CONFIRM_DELAY:
                    # Time's up for the current sequence. Check the count.
                    if len(claps) == CLAP_COUNT:
                        print(f"\n[ClapDetector] Detected exactly {CLAP_COUNT} claps within {CLAP_WINDOW}s!")
                        self.trigger_wake()
                    elif len(claps) > CLAP_COUNT:
                        print(f"\n[ClapDetector] Rejected: Detected {len(claps)} claps (too many).")
                    else:
                        pass # Ignore if fewer than CLAP_COUNT
                        
                    # Reset after evaluation
                    claps = []
                    
            except Exception as e:
                print(f"[ClapDetector] Error: {e}")
                time.sleep(0.1)

        stream.stop_stream()
        stream.close()

    def start_clap_detector(self):
        self.clap_thread = threading.Thread(target=self.clap_detector_loop, daemon=True)
        self.clap_thread.start()

    def trigger_wake(self):
        if self.state == "STANDBY":
            self.state = "ACTIVE"

    def run(self):
        print("=======================================================")
        print("🎙️  J.A.D. Bot - STANDBY/WAKE System")
        print("=======================================================")
        
        self.calibrate_ambient_noise()
        
        self.start_wake_word_detector()
        self.start_clap_detector()
        
        try:
            while self.running:
                if self.state == "STANDBY":
                    sys.stdout.write("\r[System] Standby...                         ")
                    sys.stdout.flush()
                    time.sleep(1)
                
                elif self.state == "ACTIVE":
                    print("\n\n[State] Switching to ACTIVE mode...")
                    self.bot.voice.speak("Hero is awake. How can I help you?")
                    
                    last_activity = time.time()
                    
                    while self.state == "ACTIVE":
                        time_passed = time.time() - last_activity
                        if time_passed > INACTIVITY_TIMEOUT:
                            print(f"\n[State] Inactivity timeout ({INACTIVITY_TIMEOUT}s) reached.")
                            self.bot.voice.speak("Going to sleep now.")
                            self.state = "STANDBY"
                            break
                            
                        # Listen for command
                        cmd = self.bot.voice.listen("Listening for command...", timeout=INACTIVITY_TIMEOUT - int(time_passed))
                        
                        if not cmd:
                            # Timeout occurred during listen
                            continue
                            
                        # Update activity timestamp since user said something
                        last_activity = time.time()
                        
                        cleaned = re.sub(r'[^\w\s]', '', cmd.lower().strip())
                        
                        if "hey hero go to sleep" in cleaned or cleaned == "go to sleep":
                            self.bot.voice.speak("Going to sleep now.")
                            self.state = "STANDBY"
                            break
                            
                        # Process command using the bot's existing logic
                        print(f"[User]: {cmd}")
                        reply = self.bot.execute_voice_command(cmd)
                        
                        if reply:
                            self.bot.voice.speak(reply)
                            
        except KeyboardInterrupt:
            print("\n[System] Shutting down...")
            self.running = False
            if self.stop_listening_bg:
                self.stop_listening_bg(wait_for_stop=False)
            self.pa.terminate()

if __name__ == "__main__":
    system = StandbySystem()
    system.run()
