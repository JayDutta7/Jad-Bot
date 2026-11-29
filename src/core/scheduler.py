"""Multi-Phase Scheduler for Jad-Bot:
Manages 4 scheduled daily routines configured for GMT+5:30 (Asia/Kolkata):
1. 06:00 AM (Morning): Alarm, weather, news, today's schedule, and top 3 priorities.
2. 01:00 PM (Midday): Task check-in, hydration & break reminder.
3. 06:30 PM (Evening Wrap-Up): Review completed tasks, carryover unfinished items, and evening plans.
4. 10:00 PM (Wind-Down): Review tomorrow's first morning event and log daily reflection prompt.
"""
import logging
import threading
import time
from datetime import datetime, time as dt_time, timedelta
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo

from src.core.config import (
    EVENING_ROUTINE_HOUR,
    EVENING_ROUTINE_MINUTE,
    MIDDAY_ROUTINE_HOUR,
    MIDDAY_ROUTINE_MINUTE,
    MORNING_ROUTINE_HOUR,
    MORNING_ROUTINE_MINUTE,
    TIMEZONE,
    USER_TITLE,
    WINDDOWN_ROUTINE_HOUR,
    WINDDOWN_ROUTINE_MINUTE,
    get_time_of_day_greeting,
)
from src.data.database import get_db
from src.interfaces.telegram_bot import get_telegram_bridge
from src.platform_util.desktop import set_terminal_title, show_desktop_notification
from src.services.news import get_morning_news_speech
from src.services.tools.task_manager import get_calendar_events, list_tasks
from src.services.voice import get_voice
from src.services.weather import get_current_weather

logger = logging.getLogger("JadBot.Scheduler")


class MultiPhaseScheduler:
    """Orchestrates the 4 daily routines with APScheduler (with a precision fallback)."""

    def __init__(self, bot_controller=None):
        self.bot_controller = bot_controller
        self.tz = ZoneInfo(TIMEZONE)
        self.db = get_db()
        self.voice = get_voice()
        self.telegram = get_telegram_bridge(bot_controller=bot_controller)

        self._scheduler = None
        self._fallback_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._routine_lock = threading.Lock()
        self._has_apscheduler = False

        self._init_scheduler()

    def _init_scheduler(self) -> None:
        """Initializes APScheduler BackgroundScheduler if installed; otherwise configures fallback."""
        try:
            from apscheduler.schedulers.background import BackgroundScheduler  # type: ignore
            from apscheduler.triggers.cron import CronTrigger  # type: ignore

            self._scheduler = BackgroundScheduler(timezone=self.tz)

            self._scheduler.add_job(
                self.trigger_morning_routine,
                CronTrigger(hour=MORNING_ROUTINE_HOUR, minute=MORNING_ROUTINE_MINUTE, timezone=self.tz),
                id="routine_morning",
                name="Morning Wake-Up & Briefing",
                replace_existing=True,
                max_instances=1,
            )

            self._scheduler.add_job(
                self.trigger_midday_routine,
                CronTrigger(hour=MIDDAY_ROUTINE_HOUR, minute=MIDDAY_ROUTINE_MINUTE, timezone=self.tz),
                id="routine_midday",
                name="Midday Task Check-in & Hydration",
                replace_existing=True,
                max_instances=1,
            )

            self._scheduler.add_job(
                self.trigger_evening_routine,
                CronTrigger(hour=EVENING_ROUTINE_HOUR, minute=EVENING_ROUTINE_MINUTE, timezone=self.tz),
                id="routine_evening",
                name="Evening Review & Carryover",
                replace_existing=True,
                max_instances=1,
            )

            self._scheduler.add_job(
                self.trigger_winddown_routine,
                CronTrigger(hour=WINDDOWN_ROUTINE_HOUR, minute=WINDDOWN_ROUTINE_MINUTE, timezone=self.tz),
                id="routine_winddown",
                name="Night Wind-Down & Reflection",
                replace_existing=True,
                max_instances=1,
            )

            self._has_apscheduler = True
            logger.info("[Scheduler] APScheduler initialized with 4 daily routines (GMT+5:30).")
        except ImportError:
            self._has_apscheduler = False
            logger.info("[Scheduler] APScheduler not installed. Using internal high-precision timer fallback.")

    def start(self) -> None:
        """Starts the scheduler in the background."""
        self._stop_event.clear()
        if self._has_apscheduler and self._scheduler:
            if not self._scheduler.running:
                self._scheduler.start()
                logger.info("[Scheduler] APScheduler started.")
        else:
            if not (self._fallback_thread and self._fallback_thread.is_alive()):
                self._start_fallback_loop()

    def shutdown(self) -> None:
        """Shuts down scheduler jobs and joins fallback thread cleanly."""
        self._stop_event.set()
        if self._has_apscheduler and self._scheduler and self._scheduler.running:
            try:
                self._scheduler.shutdown(wait=True)
            except Exception:
                pass
            logger.info("[Scheduler] APScheduler stopped.")
        if self._fallback_thread and self._fallback_thread.is_alive():
            self._fallback_thread.join(timeout=3.0)
            self._fallback_thread = None

    def trigger_morning_routine(self) -> None:
        """Phase 1 (06:00 AM): Alarm, weather, news, today's schedule, and top 3 priorities."""
        if not self._routine_lock.acquire(blocking=False):
            return
        try:
            set_terminal_title(f"⏰ 06:00 AM MORNING ROUTINE - {USER_TITLE}")
            logger.info("[PHASE 1: MORNING ROUTINE ACTIVATED]")

            if self.bot_controller and hasattr(self.bot_controller, "alarm"):
                self.bot_controller.alarm.start_ringing(hour=MORNING_ROUTINE_HOUR, minute=MORNING_ROUTINE_MINUTE)

            show_desktop_notification("🌅 06:00 AM Wake Up!", f"Good morning {USER_TITLE}! Time to rise and shine.")
            self.telegram.send_alarm_alert(
                title="🌅 Morning Alarm & Wake Up Briefing",
                text=f"Good morning {USER_TITLE}! Your day is beginning. Press below to dismiss or snooze.",
            )

            if self.bot_controller and hasattr(self.bot_controller, "alarm"):
                time.sleep(3)
                self.bot_controller.alarm.stop_ringing()

            greeting = get_time_of_day_greeting(self.get_current_time())
            self.voice.speak(f"{greeting} {USER_TITLE}! It is 6:00 AM. Here is your morning briefing.")

            try:
                weather = get_current_weather()
                self.voice.speak(weather.get("spoken_text", "Weather telemetry is currently unavailable."))
            except Exception as exc:
                logger.warning("[Scheduler Weather Error]: %s", exc)

            try:
                cal_events = self.db.get_calendar_events(day="today")
                if cal_events:
                    cal_summary = f"You have {len(cal_events)} scheduled events today. "
                    for idx, ev in enumerate(cal_events[:3], 1):
                        cal_summary += f"Event {idx}: {ev['title']} at {ev.get('start_time', 'today')}. "
                    self.voice.speak(cal_summary)
                else:
                    self.voice.speak("Your calendar is completely open for focused deep work today.")
            except Exception as exc:
                logger.warning("[Scheduler Calendar Error]: %s", exc)

            try:
                top_tasks = self.db.get_top_priorities(limit=3)
                if top_tasks:
                    task_summary = f"Here are your top {len(top_tasks)} priority tasks for today: "
                    for idx, t in enumerate(top_tasks, 1):
                        task_summary += f"Priority {idx}: {t['title']}. "
                    self.voice.speak(task_summary)
                else:
                    self.voice.speak("You have no pending high priority tasks on your to-do list.")
            except Exception as exc:
                logger.warning("[Scheduler Task Error]: %s", exc)

            try:
                self.voice.speak(get_morning_news_speech())
            except Exception as exc:
                logger.warning("[Scheduler News Error]: %s", exc)

            morning_telegram_msg = (
                f"🌅 <b>Good morning {USER_TITLE}!</b>\n\n"
                f"Here is your morning overview for today:\n\n"
                f"{get_calendar_events('today')}\n\n"
                f"{list_tasks('pending')}\n\n"
                f"Have a high-energy, victorious day ahead!"
            )
            self.telegram.send_proactive_message(morning_telegram_msg, parse_mode="HTML")
            set_terminal_title("🌅 Wake Up Bot - Monitoring")
        finally:
            self._routine_lock.release()

    def trigger_midday_routine(self) -> None:
        """Phase 2 (01:00 PM): Task status check-in, hydration & break reminder."""
        if not self._routine_lock.acquire(blocking=False):
            return
        try:
            set_terminal_title(f"☀️ 01:00 PM MIDDAY CHECK-IN - {USER_TITLE}")
            pending_tasks = self.db.list_tasks(status="pending")
            completed_tasks = self.db.list_tasks(status="completed")

            speech = (
                f"Good afternoon {USER_TITLE}! Midday check-in time. "
                f"You have completed {len(completed_tasks)} tasks so far, with {len(pending_tasks)} pending items. "
                "Please remember to step away from the screen, stretch, and drink a tall glass of water. "
                "Recharge your focus for a productive afternoon!"
            )

            show_desktop_notification(
                "💧 Midday Hydration & Task Check-In",
                f"You have {len(pending_tasks)} pending tasks. Stretch and drink water!",
            )
            self.voice.speak(speech)

            telegram_msg = (
                f"☀️ <b>Midday Check-In (01:00 PM)</b>\n\n"
                f"Hello {USER_TITLE}! Take a 10-minute break to stretch and hydrate 💧.\n\n"
                f"<b>Task Status:</b>\n"
                f"• Completed: {len(completed_tasks)}\n"
                f"• Pending: {len(pending_tasks)}\n\n"
                f"Use <code>/tasks</code> to review or <code>/add</code> to create new items."
            )
            self.telegram.send_proactive_message(telegram_msg, parse_mode="HTML")
            set_terminal_title("🌅 Wake Up Bot - Monitoring")
        finally:
            self._routine_lock.release()

    def trigger_evening_routine(self) -> None:
        """Phase 3 (06:30 PM): Review completed tasks, carryover unfinished items."""
        if not self._routine_lock.acquire(blocking=False):
            return
        try:
            set_terminal_title(f"🌆 06:30 PM EVENING WRAP-UP - {USER_TITLE}")
            carried_count = self.db.carryover_unfinished_tasks()
            completed_today = self.db.list_tasks(status="completed")
            pending = self.db.list_tasks(status="pending")

            speech = (
                f"Good evening {USER_TITLE}! It is 6:30 PM, time for your evening wrap-up. "
                f"Fantastic effort today with {len(completed_today)} tasks completed. "
                f"{len(pending)} unfinished items have been carried over for your review. "
                "Time to shut down work applications and enjoy your evening."
            )

            show_desktop_notification(
                "🌆 Evening Wrap-Up",
                f"Workday complete! {len(completed_today)} tasks finished. Enjoy your evening.",
            )
            self.voice.speak(speech)

            telegram_msg = (
                f"🌆 <b>Evening Wrap-Up (06:30 PM)</b>\n\n"
                f"Great job today, {USER_TITLE}!\n"
                f"• Completed tasks: {len(completed_today)}\n"
                f"• Active pending: {len(pending)}\n"
                f"• Carried over: {carried_count}\n\n"
                f"Relax and recharge this evening!"
            )
            self.telegram.send_proactive_message(telegram_msg, parse_mode="HTML")
            set_terminal_title("🌅 Wake Up Bot - Monitoring")
        finally:
            self._routine_lock.release()

    def trigger_winddown_routine(self) -> None:
        """Phase 4 (10:00 PM): Review tomorrow's first morning event and log daily reflection prompt."""
        if not self._routine_lock.acquire(blocking=False):
            return
        try:
            set_terminal_title(f"🌙 10:00 PM WIND-DOWN - {USER_TITLE}")
            tomorrow_events = self.db.get_calendar_events(day="tomorrow")
            first_event_desc = "no early scheduled meetings"
            if tomorrow_events:
                first_event = tomorrow_events[0]
                first_event_desc = f"{first_event['title']} at {first_event.get('start_time', 'morning')}"

            speech = (
                f"Good night {USER_TITLE}. It is 10:00 PM, time to wind down. "
                f"Tomorrow morning begins with {first_event_desc}. "
                "Take a quiet moment to reflect: what was your biggest win today, and what are you grateful for?"
            )

            show_desktop_notification("🌙 10:00 PM Wind-Down", f"Tomorrow starts with {first_event_desc}. Sleep well!")
            self.voice.speak(speech)

            telegram_msg = (
                f"🌙 <b>10:00 PM Wind-Down & Daily Reflection</b>\n\n"
                f"Good night {USER_TITLE}!\n"
                f"• <b>Tomorrow's First Event:</b> {first_event_desc}\n\n"
                f"📝 <i>Reflection Prompt:</i> What was your biggest win today, and what are you grateful for?\n"
                f"Reply directly to this message to log your reflection into your journal."
            )
            self.telegram.send_proactive_message(telegram_msg, parse_mode="HTML")
            set_terminal_title("🌅 Wake Up Bot - Monitoring")
        finally:
            self._routine_lock.release()

    def get_current_time(self) -> datetime:
        """Returns current localized datetime in GMT+5:30."""
        return datetime.now(self.tz)

    def get_all_routine_times_for_date(self, target_date) -> List[Tuple[str, int, int]]:
        """Returns the 4 standard daily routine times."""
        return [
            ("Morning Routine (Alarm & Briefing)", MORNING_ROUTINE_HOUR, MORNING_ROUTINE_MINUTE),
            ("Midday Routine (Check-in & Hydration)", MIDDAY_ROUTINE_HOUR, MIDDAY_ROUTINE_MINUTE),
            ("Evening Routine (Wrap-Up & Carryover)", EVENING_ROUTINE_HOUR, EVENING_ROUTINE_MINUTE),
            ("Wind-Down Routine (Reflection & Next Day)", WINDDOWN_ROUTINE_HOUR, WINDDOWN_ROUTINE_MINUTE),
        ]

    def get_next_routine_info(self) -> Tuple[str, datetime, float]:
        """Calculates the upcoming routine name, target datetime, and remaining seconds in GMT+5:30."""
        now = self.get_current_time()
        today = now.date()

        for name, h, m in self.get_all_routine_times_for_date(today):
            target = datetime.combine(today, dt_time(h, m), tzinfo=self.tz)
            if target > now:
                return name, target, (target - now).total_seconds()

        tomorrow = today + timedelta(days=1)
        target_tom = datetime.combine(tomorrow, dt_time(MORNING_ROUTINE_HOUR, MORNING_ROUTINE_MINUTE), tzinfo=self.tz)
        return "Morning Routine (Alarm & Briefing)", target_tom, (target_tom - now).total_seconds()

    def _start_fallback_loop(self) -> None:
        """Fallback thread that monitors the 4 daily times when APScheduler is not installed."""
        def _loop():
            logger.info("[Scheduler Fallback] Running precision background timer monitor.")
            last_triggered_key = ""

            while not self._stop_event.is_set():
                now = self.get_current_time()
                current_key = f"{now.date()}_{now.hour}_{now.minute}"

                if current_key != last_triggered_key:
                    if now.hour == MORNING_ROUTINE_HOUR and now.minute == MORNING_ROUTINE_MINUTE:
                        last_triggered_key = current_key
                        self.trigger_morning_routine()
                    elif now.hour == MIDDAY_ROUTINE_HOUR and now.minute == MIDDAY_ROUTINE_MINUTE:
                        last_triggered_key = current_key
                        self.trigger_midday_routine()
                    elif now.hour == EVENING_ROUTINE_HOUR and now.minute == EVENING_ROUTINE_MINUTE:
                        last_triggered_key = current_key
                        self.trigger_evening_routine()
                    elif now.hour == WINDDOWN_ROUTINE_HOUR and now.minute == WINDDOWN_ROUTINE_MINUTE:
                        last_triggered_key = current_key
                        self.trigger_winddown_routine()

                self._stop_event.wait(timeout=15.0)

        self._fallback_thread = threading.Thread(target=_loop, daemon=True, name="SchedulerFallbackThread")
        self._fallback_thread.start()


_scheduler_singleton: Optional[MultiPhaseScheduler] = None
_scheduler_lock = threading.Lock()


def get_scheduler(bot_controller=None) -> MultiPhaseScheduler:
    """Returns the thread-safe singleton MultiPhaseScheduler instance."""
    global _scheduler_singleton
    with _scheduler_lock:
        if _scheduler_singleton is None:
            _scheduler_singleton = MultiPhaseScheduler(bot_controller=bot_controller)
        elif bot_controller is not None:
            _scheduler_singleton.bot_controller = bot_controller
        return _scheduler_singleton


def reset_scheduler() -> None:
    """Shuts down and clears the scheduler singleton."""
    global _scheduler_singleton
    with _scheduler_lock:
        if _scheduler_singleton is not None:
            _scheduler_singleton.shutdown()
            _scheduler_singleton = None
