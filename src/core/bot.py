"""Core Bot Engine: Orchestrates scheduling, persisted alarms, snooze, voice interaction, and routines."""
import logging
import re
import threading
import time
from datetime import datetime, time as dt_time, timedelta
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

from src.audio.alarm import AlarmController
from src.audio.voice import VoiceEngine, get_voice
from src.core.config import (
    ALARM_HOUR,
    ALARM_MINUTE,
    CLAP_COUNT,
    CLAP_MIN_GAP,
    CLAP_THRESHOLD,
    CLAP_WAKE_ENABLED,
    CLAP_WINDOW,
    DEFAULT_SNOOZE_MINUTES,
    GREETING_TRIGGERS,
    INACTIVITY_TIMEOUT,
    MAX_ALARM_RING_SECONDS,
    SUNDAY_ALARM_HOUR,
    SUNDAY_ALARM_MINUTE,
    TIMEZONE,
    USER_TITLE,
    WAKE_RESPONSE,
    get_greeting_response,
    get_time_of_day,
    get_time_of_day_greeting,
    get_welcome_greeting,
)
from src.data.database import get_db
from src.platform_util.desktop import (
    DesktopSleepPreventer,
    get_platform_name,
    set_terminal_title,
    show_desktop_notification,
)
from src.services.news import get_morning_news_speech
from src.services.weather import get_current_weather

logger = logging.getLogger("JadBot.Core")


class WakeUpBot:
    """Manages persisted alarm scheduling, snooze, voice interaction, and morning briefings."""

    def __init__(self, db_path: Optional[str] = None, voice: Optional[VoiceEngine] = None):
        self.tz = ZoneInfo(TIMEZONE)
        self.db = get_db(db_path)
        self.alarm = AlarmController()
        self.voice = voice or get_voice()
        self.sleep_preventer = DesktopSleepPreventer()
        self.platform_name = get_platform_name()

        # Thread-safety locks and lifecycle controls
        self._state_lock = threading.RLock()
        self._alarm_config_lock = threading.RLock()
        self._routine_lock = threading.Lock()
        self._routine_active = False

        self.state = "INIT"
        self.wake_event = threading.Event()
        self._stop_event = threading.Event()
        self.claps: list = []

        # Persisted alarm override & snooze state
        self.custom_alarm_hour: Optional[int] = None
        self.custom_alarm_minute: Optional[int] = None
        self.snooze_until: Optional[datetime] = None
        self._snooze_timer: Optional[threading.Timer] = None
        self._last_triggered_alarm_key: Optional[str] = None
        self._load_persisted_alarm_state()

        self._init_services()

    def _load_persisted_alarm_state(self) -> None:
        """Restores custom alarm settings, snooze target, and duplicate guard key from SQLite."""
        try:
            settings = self.db.get_alarm_settings()
            self.custom_alarm_hour = settings.get("custom_hour")
            self.custom_alarm_minute = settings.get("custom_minute")
            self._last_triggered_alarm_key = settings.get("last_triggered_key")

            raw_snooze = settings.get("snooze_until")
            if raw_snooze:
                parsed = datetime.fromisoformat(raw_snooze)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=self.tz)
                if parsed > self.get_current_time():
                    self.snooze_until = parsed
                    self._schedule_snooze_timer(parsed)
                else:
                    self.db.set_snooze_until(None)
        except Exception as exc:
            logger.warning("[Bot] Could not load persisted alarm settings: %s", exc)

    def _init_services(self) -> None:
        """Initialize all optional advanced services gracefully."""
        try:
            from src.services.reminders import ReminderService
            self.reminders = ReminderService(alert_callback=self._reminder_callback)
        except Exception as exc:
            logger.info("Reminders disabled: %s", exc)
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

    def _reminder_callback(self, reminder_id: int, task_text: str) -> None:
        """Callback when a scheduled reminder is triggered."""
        self.alarm.start_ringing()
        try:
            self.voice.speak(f"Reminder alert! {USER_TITLE}, you asked me to remind you to: {task_text}")
        finally:
            self.alarm.stop_ringing()

    def speak_welcome_greeting(self, blocking: bool = True) -> str:
        """Speaks the opening greeting based on local time."""
        welcome_text = get_welcome_greeting(self.get_current_time())
        self.voice.speak(welcome_text, blocking=blocking)
        return welcome_text

    def check_wake_word(self, user_text: str) -> Optional[str]:
        """Checks if user text triggers the wake word and returns activation reply."""
        if self.voice.is_wake_word(user_text):
            return WAKE_RESPONSE
        return None

    def execute_voice_command(self, command: str) -> str:
        """Executes a voice command and returns the reply text."""
        cleaned = str(command or "").lower().strip()
        if any(w in cleaned for w in ["news", "headline", "headlines", "latest"]):
            return get_morning_news_speech()
        elif any(w in cleaned for w in ["weather", "temperature", "forecast"]):
            weather_data = get_current_weather()
            return weather_data.get("spoken_text", "Weather telemetry is currently unavailable.")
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
        """Returns current localized datetime in configured timezone (GMT+5:30)."""
        return datetime.now(self.tz)

    def get_alarm_time_for_date(self, target_date) -> Tuple[int, int, str]:
        """Determines alarm hour, minute, and schedule description for a given date."""
        with self._alarm_config_lock:
            if self.custom_alarm_hour is not None and self.custom_alarm_minute is not None:
                period = "AM" if self.custom_alarm_hour < 12 else "PM"
                h12 = self.custom_alarm_hour % 12 or 12
                return (
                    self.custom_alarm_hour,
                    self.custom_alarm_minute,
                    f"Custom Alarm ({h12}:{self.custom_alarm_minute:02d} {period})",
                )

        if target_date.weekday() == 6:
            return (SUNDAY_ALARM_HOUR, SUNDAY_ALARM_MINUTE, "Sunday Schedule (7:00 AM)")
        return (ALARM_HOUR, ALARM_MINUTE, "Weekday Schedule (6:30 AM)")

    def get_seconds_until_next_alarm(self) -> Tuple[float, datetime]:
        """Calculates precise seconds until next scheduled alarm or active snooze in GMT+5:30."""
        now = self.get_current_time()

        with self._alarm_config_lock:
            if self.snooze_until is not None:
                snooze_delta = (self.snooze_until - now).total_seconds()
                if snooze_delta > 0:
                    return snooze_delta, self.snooze_until

        h_today, m_today, _ = self.get_alarm_time_for_date(now.date())
        target = datetime.combine(now.date(), dt_time(h_today, m_today), tzinfo=self.tz)

        if target > now:
            return (target - now).total_seconds(), target

        tomorrow = (now + timedelta(days=1)).date()
        h_tom, m_tom, _ = self.get_alarm_time_for_date(tomorrow)
        target_tom = datetime.combine(tomorrow, dt_time(h_tom, m_tom), tzinfo=self.tz)
        return (target_tom - now).total_seconds(), target_tom

    def set_custom_alarm_time(self, hour: int, minute: int) -> str:
        """Sets and persists a user-defined custom alarm time."""
        if isinstance(hour, bool) or isinstance(minute, bool):
            raise ValueError("Hour and minute must be integers.")
        h = int(hour)
        m = int(minute)
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError(f"Invalid time: {h:02d}:{m:02d}")

        with self._alarm_config_lock:
            self.custom_alarm_hour = h
            self.custom_alarm_minute = m
            self.db.set_custom_alarm(h, m)
            self.cancel_snooze()

        period = "AM" if h < 12 else "PM"
        h12 = h % 12 or 12
        time_str = f"{h12}:{m:02d} {period}"
        return f"Alarm time has been updated to {time_str}, {USER_TITLE}."

    def reset_custom_alarm_time(self) -> str:
        """Resets and persists alarm schedule back to default (6:30 AM Mon-Sat, 7:00 AM Sun)."""
        with self._alarm_config_lock:
            self.custom_alarm_hour = None
            self.custom_alarm_minute = None
            self.db.set_custom_alarm(None, None)
            self.cancel_snooze()
        return f"Alarm schedule has been reset to default: 6:30 AM weekdays and 7:00 AM on Sundays, {USER_TITLE}."

    def _schedule_snooze_timer(self, snooze_target: datetime) -> None:
        if self._snooze_timer is not None:
            self._snooze_timer.cancel()
            self._snooze_timer = None

        delay = max(0.1, (snooze_target - self.get_current_time()).total_seconds())

        def _on_snooze_fire():
            with self._alarm_config_lock:
                self.snooze_until = None
                self._snooze_timer = None
                self.db.set_snooze_until(None)
            if not self._stop_event.is_set():
                with self._state_lock:
                    self.state = "ALARM"
                self.wake_event.set()
                self.alarm.start_ringing(hour=snooze_target.hour, minute=snooze_target.minute)

        timer = threading.Timer(delay, _on_snooze_fire)
        timer.daemon = True
        timer.name = "AlarmSnoozeTimer"
        timer.start()
        self._snooze_timer = timer

    def snooze_alarm(self, minutes: int = DEFAULT_SNOOZE_MINUTES) -> str:
        """Stops ringing and schedules a persistent snooze re-trigger after `minutes`."""
        if isinstance(minutes, bool):
            raise ValueError("Snooze minutes must be an integer.")
        mins = int(minutes)
        if not (1 <= mins <= 120):
            raise ValueError("Snooze duration must be between 1 and 120 minutes.")

        self.alarm.stop_ringing()
        with self._alarm_config_lock:
            snooze_dt = self.get_current_time() + timedelta(minutes=mins)
            self.snooze_until = snooze_dt
            self.db.set_snooze_until(snooze_dt.isoformat())
            self._schedule_snooze_timer(snooze_dt)

        time_str = snooze_dt.strftime("%I:%M %p")
        return f"Alarm snoozed for {mins} minutes until {time_str}, {USER_TITLE}."

    def cancel_snooze(self) -> None:
        """Cancels any pending snooze timer and clears persisted snooze state."""
        with self._alarm_config_lock:
            if self._snooze_timer is not None:
                self._snooze_timer.cancel()
                self._snooze_timer = None
            self.snooze_until = None
            try:
                self.db.set_snooze_until(None)
            except Exception:
                pass

    def dismiss_alarm(self) -> str:
        """Dismisses active alarm and clears pending snoozes."""
        self.alarm.stop_ringing()
        self.cancel_snooze()
        greeting = get_time_of_day_greeting(self.get_current_time())
        return f"Alarm silenced. {greeting} {USER_TITLE}!"

    def parse_alarm_time_command(self, text: str) -> Optional[Tuple[str, Optional[int], Optional[int]]]:
        """Parses conversational user commands to change or reset alarm time."""
        t = str(text or "").lower().strip()
        if "reset" in t and ("alarm" in t or "schedule" in t or "default" in t or "time" in t):
            return ("reset", None, None)
        if "default alarm" in t or "default schedule" in t:
            return ("reset", None, None)

        match = re.search(
            r"(?:alarm|wake me up|wake up|time)(?:.*?(?:to|at|for|\bis\b))?\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?",
            t,
        )
        if not match:
            match = re.search(r"\b(?:at\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", t)

        if match:
            h = int(match.group(1))
            m = int(match.group(2)) if match.group(2) else 0
            ampm = match.group(3).lower() if match.group(3) else None

            if ampm == "pm" and h < 12:
                h += 12
            elif ampm == "am" and h == 12:
                h = 0

            if 0 <= h <= 23 and 0 <= m <= 59:
                return ("set", h, m)

        return None

    def trigger_morning_routine(self) -> bool:
        """Executes the alarm and conversational assistant workflow with concurrency protection."""
        if not self._routine_lock.acquire(blocking=False):
            logger.info("[Bot] Morning routine already running; skipping duplicate invocation.")
            return False

        self._routine_active = True
        try:
            now = self.get_current_time()
            h_today, m_today, _ = self.get_alarm_time_for_date(now.date())
            trigger_key = f"{now.date().isoformat()}_{now.hour:02d}_{now.minute:02d}"
            self._last_triggered_alarm_key = trigger_key
            try:
                self.db.set_last_triggered_alarm_key(trigger_key)
            except Exception:
                pass

            set_terminal_title("⏰ WAKE UP BOT - ALARM ACTIVE")
            print("\n==========================================")
            print(f"⏰ [WAKE UP BOT ACTIVATED] Time: {now.strftime('%d/%m/%Y %I:%M:%S %p %Z')}")
            print(f"🖥️  Platform: {self.platform_name}")
            print("==========================================")

            self.alarm.start_ringing(hour=h_today, minute=m_today)

            current_greeting = get_time_of_day_greeting(self.get_current_time())
            tod = get_time_of_day(self.get_current_time())
            print(f"[Bot] Waiting for greeting ('{current_greeting}') to silence alarm...")
            greeted = False
            start_time = time.monotonic()

            while not greeted and not self._stop_event.is_set():
                if not self.alarm.is_ringing:
                    greeted = True
                    break

                user_input = self.voice.listen(
                    f"Say '{current_greeting}' (or type and press Enter) to turn off the alarm: ",
                    timeout=15,
                )
                cleaned = user_input.strip().lower()

                if any(g in cleaned for g in GREETING_TRIGGERS) or any(
                    t in cleaned for t in ["morning", "noon", "afternoon", "evening"]
                ):
                    greeted = True
                    self.alarm.stop_ringing()
                elif any(w in cleaned for w in ["stop", "off", "dismiss", "wake up", "quit"]):
                    greeted = True
                    self.alarm.stop_ringing()
                elif cleaned == "" and not self.voice.mic_available:
                    greeted = True
                    self.alarm.stop_ringing()

                if time.monotonic() - start_time > MAX_ALARM_RING_SECONDS:
                    logger.info("[Bot] Alarm timeout reached.")
                    self.alarm.stop_ringing()
                    break

            if self._stop_event.is_set():
                self.alarm.stop_ringing()
                return True

            set_terminal_title(f"🤖 JAD Assistant - {current_greeting}")
            self.voice.speak(get_greeting_response(self.get_current_time()))

            while not self._stop_event.is_set():
                command = self.voice.listen(
                    f"What would you like me to do, {USER_TITLE}? (Waiting 15s for command, or 'that is all')",
                    timeout=15,
                )
                cleaned_cmd = command.strip().lower()

                if cleaned_cmd == "":
                    self.voice.speak(f"No command received. Going to standby now, {USER_TITLE}.")
                    break
                elif any(keyword in cleaned_cmd for keyword in ["news", "headline", "headlines", "latest"]):
                    show_desktop_notification(
                        f"📰 {current_greeting} News Briefing",
                        "Fetching and reading today's top English headlines.",
                    )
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
                    reply = self.execute_voice_command(command)
                    self.voice.speak(reply)

            set_terminal_title("🌅 Wake Up Bot - Standby")
            logger.info("[Bot] Morning routine completed. Resuming daily watch.")
            return True
        finally:
            self.alarm.stop_ringing()
            self._routine_active = False
            self._routine_lock.release()

    def _speech_callback(self, recognizer, audio) -> None:
        with self._state_lock:
            if self.state != "STANDBY":
                return
        try:
            import speech_recognition as sr  # type: ignore
            try:
                text = recognizer.recognize_google(audio, language="en-IN").lower().strip()
            except Exception:
                text = recognizer.recognize_google(audio).lower().strip()

            logger.debug("[Mic Heard in Standby]: '%s'", text)
            if self.voice.is_wake_word(text):
                logger.info("[WakeWord Activated]: Switching to ACTIVE mode.")
                with self._state_lock:
                    self.state = "ACTIVE"
                self.wake_event.set()
        except Exception:
            pass

    def _clap_callback(self, audio_chunk, sample_width) -> None:
        if not CLAP_WAKE_ENABLED:
            return
        with self._state_lock:
            if self.state != "STANDBY":
                return
        try:
            import numpy as np  # type: ignore
            audio_data = np.frombuffer(audio_chunk, dtype=np.int16)
            peak = int(np.max(np.abs(audio_data)))
            now = time.time()

            if peak > CLAP_THRESHOLD:
                if not self.claps or (now - self.claps[-1]) > CLAP_MIN_GAP:
                    if self.claps and (now - self.claps[0]) > CLAP_WINDOW:
                        self.claps = [now]
                    else:
                        self.claps.append(now)

            if self.claps and (now - self.claps[-1]) > 0.8:
                if len(self.claps) == CLAP_COUNT:
                    with self._state_lock:
                        self.state = "ACTIVE"
                    self.wake_event.set()
                self.claps = []
        except Exception:
            pass

    def _set_web_agent_state(self, new_state: str) -> None:
        try:
            from src.server.web import BotAPIServer
            BotAPIServer.set_agent_state(new_state)
        except Exception:
            pass

    def _run_active_mode(self) -> None:
        logger.info("[State] Switching to ACTIVE mode...")
        self._set_web_agent_state("speaking")
        self.voice.speak(f"Hello {USER_TITLE}, JAD is awake. How can I help you?")
        last_activity = time.monotonic()
        self._set_web_agent_state("listening")

        while self.state == "ACTIVE" and not self._stop_event.is_set():
            time_passed = time.monotonic() - last_activity
            if time_passed > INACTIVITY_TIMEOUT:
                logger.info("[State] Inactivity timeout (%ss) reached.", INACTIVITY_TIMEOUT)
                self.voice.speak(f"Going to standby now, {USER_TITLE}.")
                break

            remaining = max(1, int(INACTIVITY_TIMEOUT - time_passed))
            cmd = self.voice.listen("Listening for command...", timeout=remaining)
            if not cmd:
                continue

            last_activity = time.monotonic()
            cleaned = re.sub(r"[^\w\s]", "", cmd.lower().strip())

            if any(phrase in cleaned for phrase in ["go to sleep", "sleep jad", "jad go to sleep", "sleep now"]):
                self.voice.speak(f"Going to standby now, {USER_TITLE}.")
                break

            self._set_web_agent_state("thinking")
            reply = self.execute_voice_command(cmd)
            if reply:
                self._set_web_agent_state("speaking")
                self.voice.speak(reply)
            self._set_web_agent_state("listening")

    def _check_due_alarm(self, scheduled_target: datetime) -> bool:
        """Checks whether scheduled_target has been reached and hasn't already fired this minute."""
        now = self.get_current_time()
        if now < scheduled_target:
            return False

        trigger_key = f"{scheduled_target.date().isoformat()}_{scheduled_target.hour:02d}_{scheduled_target.minute:02d}"
        if trigger_key == self._last_triggered_alarm_key:
            return False

        # Only trigger if within a 59-second window of target minute
        if (now - scheduled_target).total_seconds() <= 60:
            self._last_triggered_alarm_key = trigger_key
            try:
                self.db.set_last_triggered_alarm_key(trigger_key)
            except Exception:
                pass
            return True
        return False

    def run_scheduler(self, prevent_sleep: bool = True) -> None:
        """Continuously monitors time, wakes on voice/API events, and fires daily alarm accurately."""
        set_terminal_title("🌅 Wake Up Bot - Monitoring")
        print("\n==========================================")
        print("🌅 Wake Up & Morning Assistant Bot")
        print(f"🖥️  Platform: {self.platform_name}")
        print(f"🌐 Timezone: {TIMEZONE} (GMT+5:30)")
        h_today, m_today, desc = self.get_alarm_time_for_date(self.get_current_time().date())
        print(f"⏰ Next Alarm Schedule: {h_today:02d}:{m_today:02d} ({desc})")
        print("==========================================\n")

        if prevent_sleep:
            self.sleep_preventer.activate()

        with self._state_lock:
            self.state = "STANDBY"
        self.voice.start_standby_listening(self._speech_callback, self._clap_callback)

        try:
            while not self._stop_event.is_set():
                seconds_remaining, next_target = self.get_seconds_until_next_alarm()
                wait_timeout = max(0.1, min(seconds_remaining, 1.0))

                event_triggered = self.wake_event.wait(timeout=wait_timeout)
                if self._stop_event.is_set():
                    break

                if event_triggered:
                    self.wake_event.clear()
                    self.voice.stop_standby_listening()

                    with self._state_lock:
                        cur_state = self.state

                    if cur_state == "ACTIVE":
                        self._run_active_mode()
                    elif cur_state == "ALARM":
                        self.trigger_morning_routine()

                    if self._stop_event.is_set():
                        break

                    with self._state_lock:
                        self.state = "STANDBY"
                    self._set_web_agent_state("idle")
                    self.claps = []
                    self.voice.start_standby_listening(self._speech_callback, self._clap_callback)
                else:
                    if self._check_due_alarm(next_target):
                        with self._state_lock:
                            self.state = "ALARM"
                        self.wake_event.set()
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Gracefully stops scheduler, alarms, audio, reminders, and sleep locks."""
        self._stop_event.set()
        self.wake_event.set()
        self.cancel_snooze()
        try:
            self.alarm.shutdown()
        except Exception:
            pass
        try:
            self.voice.shutdown()
        except Exception:
            pass
        if getattr(self, "reminders", None) is not None and hasattr(self.reminders, "shutdown"):
            try:
                self.reminders.shutdown()
            except Exception:
                pass
        try:
            self.sleep_preventer.deactivate()
        except Exception:
            pass
