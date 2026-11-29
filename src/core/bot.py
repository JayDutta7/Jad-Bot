import re
import time
from datetime import datetime, timedelta
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

from src.audio.alarm import AlarmController
from src.audio.voice import VoiceEngine
from src.core.config import (
    ALARM_HOUR,
    ALARM_MINUTE,
    GREETING_RESPONSE,
    GREETING_TRIGGER,
    GREETING_TRIGGERS,
    SUNDAY_ALARM_HOUR,
    SUNDAY_ALARM_MINUTE,
    TIMEZONE,
    USER_TITLE,
    WAKE_RESPONSE,
    WAKE_WORDS,
    get_greeting_response,
    get_time_of_day,
    get_time_of_day_greeting,
    get_welcome_greeting,
    WAKE_PHRASE,
    WAKE_COMMANDS,
    CLAP_WAKE_ENABLED,
    CLAP_COUNT,
    CLAP_THRESHOLD,
    CLAP_MIN_GAP,
    CLAP_WINDOW,
    INACTIVITY_TIMEOUT,
)
from src.platform_util.desktop import (
    DesktopSleepPreventer,
    get_platform_name,
    set_terminal_title,
    show_desktop_notification,
)
from src.services.news import get_morning_news_speech
from src.services.weather import get_current_weather


class WakeUpBot:
    """Manages scheduling, alarm ringer, voice interaction, and morning news briefings."""

    def __init__(self):
        self.tz = ZoneInfo(TIMEZONE)
        self.alarm = AlarmController()
        self.voice = VoiceEngine()
        self.sleep_preventer = DesktopSleepPreventer()
        self.platform_name = get_platform_name()
        # Custom user-defined alarm override (if None, follows 6:30 AM weekdays / 7:00 AM Sunday)
        self.custom_alarm_hour: Optional[int] = None
        self.custom_alarm_minute: Optional[int] = None
        
        # [WAKE-SYSTEM] State tracking
        import threading
        self.state = "INIT"
        self.wake_event = threading.Event()
        self.claps = []
        
        # Initialize new services
        self._init_services()

    def _init_services(self):
        """Initialize all optional advanced services."""
        try:
            from src.services.reminders import ReminderService
            self.reminders = ReminderService(alert_callback=self._reminder_callback)
        except Exception as e:
            print(f"Reminders disabled: {e}")
            self.reminders = None

        try:
            from src.services.memory import MemoryService
            self.memory = MemoryService()
        except Exception:
            self.memory = None

        try:
            from src.services.search import SearchService
            self.search = SearchService()
        except Exception:
            self.search = None

        try:
            from src.services.expenses import ExpenseService
            self.expenses = ExpenseService()
        except Exception:
            self.expenses = None

        try:
            from src.services.calendar_service import CalendarService
            self.calendar = CalendarService()
        except Exception:
            self.calendar = None

        try:
            from src.services.places import PlacesService
            self.places = PlacesService()
        except Exception:
            self.places = None

        try:
            from src.services.rag import DocumentRAGService
            self.rag = DocumentRAGService()
        except Exception:
            self.rag = None

    def _reminder_callback(self, reminder_id: int, task_text: str):
        """Callback when a scheduled reminder is triggered."""
        self.alarm.start_ringing()
        self.voice.speak(f"Reminder alert! {USER_TITLE}, you asked me to remind you to: {task_text}")
        self.alarm.stop_ringing()

    def speak_welcome_greeting(self, blocking: bool = True) -> str:
        """Speaks the opening greeting based on local time: 'Good morning/noon/afternoon/evening Boss, how may I help you?'"""
        welcome_text = get_welcome_greeting(self.get_current_time())
        self.voice.speak(welcome_text, blocking=blocking)
        return welcome_text

    def check_wake_word(self, user_text: str) -> Optional[str]:
        """Checks if user text triggers the wake word ('Hello Jad') and returns activation reply."""
        if self.voice.is_wake_word(user_text):
            return WAKE_RESPONSE
        return None

    def execute_voice_command(self, command: str) -> str:
        """Executes a voice command and returns the reply text."""
        cleaned = command.lower().strip()
        if any(w in cleaned for w in ["news", "headline", "headlines", "latest"]):
            return get_morning_news_speech()
        elif any(w in cleaned for w in ["weather", "temperature", "forecast"]):
            weather_data = get_current_weather()
            return weather_data.get("spoken_text", "Weather is clear.")
        elif any(w in cleaned for w in ["tasks", "todo", "reminder", "reminders"]):
            if hasattr(self, "reminders") and self.reminders:
                tasks = self.reminders.list_pending_reminders()
                if tasks:
                    return f"You have {len(tasks)} pending reminders, {USER_TITLE}."
                return f"No pending tasks found, {USER_TITLE}."
            return f"You have no pending tasks right now, {USER_TITLE}."
        else:
            from src.services.news import get_conversational_chat_reply
            return get_conversational_chat_reply(command)

    def get_current_time(self) -> datetime:
        """Returns current localized datetime in GMT +5:30."""
        return datetime.now(self.tz)

    def get_alarm_time_for_date(self, target_date) -> Tuple[int, int, str]:
        """
        Determines the alarm hour, minute, and schedule description for a given date.
        If a custom alarm time is set by the user, that overrides default schedules.
        Otherwise:
          - Sunday (target_date.weekday() == 6): SUNDAY_ALARM_HOUR : SUNDAY_ALARM_MINUTE (7:00 AM)
          - Mon-Sat: ALARM_HOUR : ALARM_MINUTE (6:30 AM)
        """
        if self.custom_alarm_hour is not None and self.custom_alarm_minute is not None:
            period = "AM" if self.custom_alarm_hour < 12 else "PM"
            h12 = self.custom_alarm_hour % 12 or 12
            return (
                self.custom_alarm_hour,
                self.custom_alarm_minute,
                f"Custom Alarm ({h12}:{self.custom_alarm_minute:02d} {period})"
            )

        if target_date.weekday() == 6:  # Sunday
            return (SUNDAY_ALARM_HOUR, SUNDAY_ALARM_MINUTE, "Sunday Schedule (7:00 AM)")
        else:
            return (ALARM_HOUR, ALARM_MINUTE, "Weekday Schedule (6:30 AM)")

    def get_seconds_until_next_alarm(self) -> Tuple[float, datetime]:
        """
        Calculates precise seconds until next alarm in GMT+5:30.
        Respects default 6:30 AM weekdays, 7:00 AM Sundays, and custom user overrides.
        """
        now = self.get_current_time()

        # 1. Test today's alarm time
        h_today, m_today, _ = self.get_alarm_time_for_date(now.date())
        target = now.replace(
            hour=h_today,
            minute=m_today,
            second=0,
            microsecond=0
        )

        if target > now:
            delta = (target - now).total_seconds()
            return delta, target

        # 2. Today's alarm has passed, calculate for tomorrow
        tomorrow = (now + timedelta(days=1)).date()
        h_tom, m_tom, _ = self.get_alarm_time_for_date(tomorrow)
        target_tom = now.replace(
            year=tomorrow.year,
            month=tomorrow.month,
            day=tomorrow.day,
            hour=h_tom,
            minute=m_tom,
            second=0,
            microsecond=0
        )
        delta = (target_tom - now).total_seconds()
        return delta, target_tom

    def set_custom_alarm_time(self, hour: int, minute: int) -> str:
        """Sets a user-defined custom alarm time and returns confirmation text."""
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"Invalid time: {hour:02d}:{minute:02d}")
        self.custom_alarm_hour = hour
        self.custom_alarm_minute = minute
        period = "AM" if hour < 12 else "PM"
        h12 = hour % 12 or 12
        time_str = f"{h12}:{minute:02d} {period}"
        return f"Alarm time has been updated to {time_str}, {USER_TITLE}."

    def reset_custom_alarm_time(self) -> str:
        """Resets alarm schedule back to default (6:30 AM Mon-Sat, 7:00 AM Sun)."""
        self.custom_alarm_hour = None
        self.custom_alarm_minute = None
        return f"Alarm schedule has been reset to default: 6:30 AM weekdays and 7:00 AM on Sundays, {USER_TITLE}."

    def parse_alarm_time_command(self, text: str) -> Optional[Tuple[str, Optional[int], Optional[int]]]:
        """
        Parses conversational user commands to change or reset alarm time.
        Returns ('reset', None, None) or ('set', hour_24, minute) or None.
        """
        t = text.lower().strip()
        if "reset" in t and ("alarm" in t or "schedule" in t or "default" in t or "time" in t):
            return ("reset", None, None)
        if "default alarm" in t or "default schedule" in t:
            return ("reset", None, None)

        # Match phrases like:
        # "set alarm to 7:30 am", "change alarm to 8 am", "wake me up at 6.30 am", "set alarm 7 am"
        match = re.search(
            r'(?:alarm|wake me up|wake up|time)(?:.*?(?:to|at|for|\bis\b))?\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?',
            t
        )
        if not match:
            match = re.search(r'\b(?:at\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b', t)

        if match:
            h = int(match.group(1))
            m = int(match.group(2)) if match.group(2) else 0
            ampm = match.group(3).lower() if match.group(3) else None

            if ampm == "pm" and h < 12:
                h += 12
            elif ampm == "am" and h == 12:
                h = 0
            elif ampm is None and 1 <= h <= 5:
                # e.g., "set alarm to 5" in morning wake up context usually means 5 AM
                pass

            if 0 <= h <= 23 and 0 <= m <= 59:
                return ("set", h, m)

        return None

    def trigger_morning_routine(self):
        """Executes the alarm and conversational assistant workflow."""
        set_terminal_title("⏰ 6:00 AM WAKE UP BOT - ALARM ACTIVE")
        print("\n==========================================")
        print(f"⏰ [WAKE UP BOT ACTIVATED] Time: {self.get_current_time().strftime('%d/%m/%Y %I:%M:%S %p %Z')}")
        print(f"🖥️  Platform: {self.platform_name}")
        print("==========================================")

        # 1. Start ringing the device alarm
        self.alarm.start_ringing()

        # 2. Wait for user greeting to silence alarm
        current_greeting = get_time_of_day_greeting(self.get_current_time())
        tod = get_time_of_day(self.get_current_time())
        print(f"[Bot] Waiting for greeting ('{current_greeting}') to silence alarm...")
        greeted = False
        start_time = time.time()

        while not greeted:
            user_input = self.voice.listen(f"Say '{current_greeting}' (or type and press Enter) to turn off the alarm: ")
            cleaned = user_input.strip().lower()

            if any(g in cleaned for g in GREETING_TRIGGERS) or any(t in cleaned for t in ["morning", "noon", "afternoon", "evening"]):
                greeted = True
                self.alarm.stop_ringing()
            elif any(w in cleaned for w in ["stop", "off", "dismiss", "wake up", "quit"]):
                greeted = True
                self.alarm.stop_ringing()
            elif cleaned == "":
                greeted = True
                self.alarm.stop_ringing()

            # Prevent endless loop if unattended (timeout after 2 minutes)
            if time.time() - start_time > 120:
                print("[Bot] Alarm timeout reached.")
                self.alarm.stop_ringing()
                break

        # 3. Respond with configured greeting based on current local time
        set_terminal_title(f"🤖 JAD Assistant - {current_greeting}")
        self.voice.speak(get_greeting_response(self.get_current_time()))

        # 4. Assistant Interaction Loop (waits 10-15s for user command)
        while True:
            command = self.voice.listen(
                f"What would you like me to do, {USER_TITLE}? (Waiting 15s for command, or 'that is all')",
                timeout=15
            )
            cleaned_cmd = command.strip().lower()

            if cleaned_cmd == "":
                self.voice.speak(f"No command received. Going to standby now, {USER_TITLE}.")
                break
            elif any(keyword in cleaned_cmd for keyword in ["news", "headline", "headlines", "latest"]):
                show_desktop_notification(f"📰 {current_greeting} News Briefing", "Fetching and reading today's top English headlines.")
                self.voice.speak(f"Fetching the latest English news for you, {USER_TITLE}...")
                speech_text = get_morning_news_speech()
                self.voice.speak(speech_text)
                self.voice.speak(f"Is there anything else I can help you with, {USER_TITLE}?")
            elif any(keyword in cleaned_cmd for keyword in ["weather", "temperature", "forecast", "climate", "rain", "umbrella"]):
                show_desktop_notification("⛅ Today's Weather", "Fetching today's weather forecast...")
                self.voice.speak(f"Checking today's weather for you, {USER_TITLE}...")
                weather_data = get_current_weather()
                self.voice.speak(weather_data["spoken_text"])
                self.voice.speak(f"Is there anything else I can help you with, {USER_TITLE}?")
            elif any(keyword in cleaned_cmd for keyword in ["no", "that's all", "that is all", "stop", "exit", "thank you", "thanks", "bye"]):
                self.voice.speak(f"Have an awesome and productive {tod} ahead, {USER_TITLE}!")
                break
            else:
                self.voice.speak(
                    f"I heard: '{command}'. You can ask me to 'read the latest news', or say 'that is all' to finish."
                )

        set_terminal_title("🌅 Wake Up Bot - Standby")
        print("[Bot] Morning routine completed. Resuming daily watch.")

    # [WAKE-SYSTEM] Background callback for Speech Recognition
    def _speech_callback(self, recognizer, audio):
        if self.state != "STANDBY": return
        try:
            import speech_recognition as sr
            # Try recognize_google with Indian English first, fallback to standard
            try:
                text = recognizer.recognize_google(audio, language="en-IN").lower().strip()
            except Exception:
                text = recognizer.recognize_google(audio).lower().strip()

            print(f"\n[Mic Heard in Standby]: '{text}'", flush=True)

            cleaned = re.sub(r'[^\w\s]', ' ', text.lower()).strip()
            cleaned = re.sub(r'\s+', ' ', cleaned)

            # Wake up on commands: "Hello, Jad", "Hi, Jad", "Wakeup, Jad", "Hey, Jad", "Jad"
            # as well as individual wake words (hello, hi, hey, wakeup, wake up, jad)
            wake_regex = r'\b(?:hello|hi|hey|wakeup|wake\s*up|jad|chad|jed|jet)\b'
            is_wake = bool(re.search(wake_regex, cleaned))


            if is_wake:
                print(f"✨ [WakeWord Activated]: Detected command '{text}' -> Switching to ACTIVE!", flush=True)
                self.state = "ACTIVE"
                self.wake_event.set()
            else:
                print(f"[Standby] Non-wake speech ignored: '{text}' (Say 'Hello, Jad' or 'Wake up, Jad')", flush=True)
        except sr.UnknownValueError:
            # Low audio / ambient noise where speech was not discernible
            pass
        except sr.RequestError as e:
            print(f"\n[STT Service Notice]: Google Speech API unreachable ({e})", flush=True)
        except Exception as e:
            print(f"\n[Speech Error in Standby]: {e}", flush=True)


    # [WAKE-SYSTEM] Background callback for Clap Detection
    def _clap_callback(self, audio_chunk, sample_width):
        if not CLAP_WAKE_ENABLED or self.state != "STANDBY":
            return
        try:
            import numpy as np
            audio_data = np.frombuffer(audio_chunk, dtype=np.int16)
            peak = np.max(np.abs(audio_data))
            now = time.time()
            
            if peak > CLAP_THRESHOLD:
                if not self.claps or (now - self.claps[-1]) > CLAP_MIN_GAP:
                    if self.claps and (now - self.claps[0]) > CLAP_WINDOW:
                        self.claps = [now]
                    else:
                        self.claps.append(now)
                        
            if len(self.claps) > 0 and (now - self.claps[-1]) > 0.8: # CLAP_CONFIRM_DELAY
                if len(self.claps) == CLAP_COUNT:
                    print(f"\n[ClapDetector] Detected exactly {CLAP_COUNT} claps!")
                    self.state = "ACTIVE"
                    self.wake_event.set()
                elif len(self.claps) > CLAP_COUNT:
                    print(f"\n[ClapDetector] Rejected: Detected {len(self.claps)} claps (too many).")
                self.claps = []
        except Exception as e:
            pass

    # [WAKE-SYSTEM] Active Mode Loop
    def _run_active_mode(self):
        print("\n\n[State] Switching to ACTIVE mode...")
        try:
            from src.server.web import BotAPIServer
            BotAPIServer.agent_state = "speaking"
        except ImportError: pass
        
        self.voice.speak(f"Hello {USER_TITLE}, JAD is awake. How can I help you?")
        last_activity = time.time()
        
        try:
            from src.server.web import BotAPIServer
            BotAPIServer.agent_state = "listening"
        except ImportError: pass
        
        while self.state == "ACTIVE":
            time_passed = time.time() - last_activity
            if time_passed > INACTIVITY_TIMEOUT:
                print(f"\n[State] Inactivity timeout ({INACTIVITY_TIMEOUT}s) reached.")
                self.voice.speak(f"Going to standby now, {USER_TITLE}.")
                break
                
            cmd = self.voice.listen("Listening for command...", timeout=int(INACTIVITY_TIMEOUT - time_passed))
            
            if not cmd:
                continue
                
            last_activity = time.time()
            cleaned = re.sub(r'[^\w\s]', '', cmd.lower().strip())
            
            if any(phrase in cleaned for phrase in ["go to sleep", "sleep jad", "jad go to sleep", "sleep now"]):
                self.voice.speak(f"Going to standby now, {USER_TITLE}.")
                break
                
            print(f"[User]: {cmd}")
            try:
                from src.server.web import BotAPIServer
                BotAPIServer.agent_state = "thinking"
            except ImportError: pass
            
            reply = self.execute_voice_command(cmd)
            
            if reply:
                try:
                    from src.server.web import BotAPIServer
                    BotAPIServer.agent_state = "speaking"
                except ImportError: pass
                self.voice.speak(reply)
                
            try:
                from src.server.web import BotAPIServer
                BotAPIServer.agent_state = "listening"
            except ImportError: pass


    def run_scheduler(self, prevent_sleep: bool = True):
        """Continuously monitors time and triggers routine every day at 6:00 AM IST."""
        set_terminal_title("🌅 Wake Up Bot - Monitoring (Daily 6:00 AM IST)")
        print("\n==========================================")
        print("🌅 Wake Up & Morning Assistant Bot")
        print(f"🖥️  Platform: {self.platform_name}")
        print(f"🌐 Timezone: {TIMEZONE} (GMT+5:30)")
        print(f"⏰ Daily Wake-Up Time: {ALARM_HOUR:02d}:{ALARM_MINUTE:02d} AM IST")
        print("==========================================\n")

        if prevent_sleep:
            self.sleep_preventer.activate()

        # [WAKE-SYSTEM] Start STANDBY listeners
        print("\n[System] Entering STANDBY mode. Listening ONLY for wake commands: 'Hello, Jad', 'Hi, Jad', 'Wakeup, Jad', 'Hey, Jad', 'Jad'...")
        self.state = "STANDBY"
        self.voice.start_standby_listening(self._speech_callback, self._clap_callback)
        
        try:
            while True:
                # 1. Wait for wake event OR alarm timeout
                seconds_remaining, next_target = self.get_seconds_until_next_alarm()
                timeout = min(seconds_remaining, 1.0) # Check events every second
                
                event_triggered = self.wake_event.wait(timeout=max(0.1, timeout))
                
                if event_triggered:
                    self.wake_event.clear()
                    # Stop background listening to release microphone for active mode
                    self.voice.stop_standby_listening()
                    
                    if self.state == "ACTIVE":
                        self._run_active_mode()
                    elif self.state == "ALARM":
                        self.trigger_morning_routine()
                        
                    # Return to standby
                    self.state = "STANDBY"
                    print("\n[System] Returning to STANDBY. Listening ONLY for wake commands: 'Hello, Jad', 'Hi, Jad', 'Wakeup, Jad', 'Hey, Jad', 'Jad'...")

                    try:
                        from src.server.web import BotAPIServer
                        BotAPIServer.agent_state = "idle"
                    except ImportError:
                        pass
                    self.claps = []
                    self.voice.start_standby_listening(self._speech_callback, self._clap_callback)
                else:
                    # Timeout reached, check if we need to ring alarm
                    seconds_remaining, _ = self.get_seconds_until_next_alarm()
                    if seconds_remaining <= 0:
                        self.state = "ALARM"
                        self.wake_event.set()
        finally:
            self.voice.stop_standby_listening()
            if prevent_sleep:
                self.sleep_preventer.deactivate()
