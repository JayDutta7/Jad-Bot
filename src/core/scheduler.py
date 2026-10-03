"""Multi-Phase Scheduler for Jad-Bot:
Manages 4 scheduled daily routines configured for GMT+5:30 (Asia/Kolkata) using APScheduler:
1. 06:00 AM (Morning): Alarm, weather, news, today's schedule, and top 3 priorities.
2. 01:00 PM (Midday): Task check-in, hydration & break reminder.
3. 06:30 PM (Evening Wrap-Up): Review completed tasks, carryover unfinished items, and evening plans.
4. 10:00 PM (Wind-Down): Review tomorrow's first morning event and log daily reflection prompt.
"""
import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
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
        self._has_apscheduler = False

        self._init_scheduler()

    def _init_scheduler(self):
        """Initializes APScheduler BackgroundScheduler if installed; otherwise configures fallback."""
        try:
            from apscheduler.schedulers.background import BackgroundScheduler  # type: ignore
            from apscheduler.triggers.cron import CronTrigger  # type: ignore

            self._scheduler = BackgroundScheduler(timezone=self.tz)

            # 1. 06:00 AM Morning Routine
            self._scheduler.add_job(
                self.trigger_morning_routine,
                CronTrigger(
                    hour=MORNING_ROUTINE_HOUR,
                    minute=MORNING_ROUTINE_MINUTE,
                    timezone=self.tz
                ),
                id="routine_morning",
                name="Morning Wake-Up & Briefing",
                replace_existing=True,
            )

            # 2. 01:00 PM Midday Routine
            self._scheduler.add_job(
                self.trigger_midday_routine,
                CronTrigger(
                    hour=MIDDAY_ROUTINE_HOUR,
                    minute=MIDDAY_ROUTINE_MINUTE,
                    timezone=self.tz
                ),
                id="routine_midday",
                name="Midday Task Check-in & Hydration",
                replace_existing=True,
            )

            # 3. 06:30 PM Evening Wrap-Up
            self._scheduler.add_job(
                self.trigger_evening_routine,
                CronTrigger(
                    hour=EVENING_ROUTINE_HOUR,
                    minute=EVENING_ROUTINE_MINUTE,
                    timezone=self.tz
                ),
                id="routine_evening",
                name="Evening Review & Carryover",
                replace_existing=True,
            )

            # 4. 10:00 PM Wind-Down Routine
            self._scheduler.add_job(
                self.trigger_winddown_routine,
                CronTrigger(
                    hour=WINDDOWN_ROUTINE_HOUR,
                    minute=WINDDOWN_ROUTINE_MINUTE,
                    timezone=self.tz
                ),
                id="routine_winddown",
                name="Night Wind-Down & Reflection",
                replace_existing=True,
            )

            self._has_apscheduler = True
            logger.info("[Scheduler] APScheduler initialized with 4 daily routines (GMT+5:30).")
        except ImportError:
            self._has_apscheduler = False
            logger.info("[Scheduler] APScheduler not installed. Using internal high-precision timer fallback.")

    def start(self):
        """Starts the scheduler in the background."""
        if self._has_apscheduler and self._scheduler:
            if not self._scheduler.running:
                self._scheduler.start()
                logger.info("[Scheduler] APScheduler started.")
        else:
            self._start_fallback_loop()

    def shutdown(self):
        """Shuts down scheduler jobs cleanly."""
        self._stop_event.set()
        if self._has_apscheduler and self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("[Scheduler] APScheduler stopped.")

    # ---------------- 4 Daily Scheduled Routines ----------------

    def trigger_morning_routine(self):
        """Phase 1 (06:00 AM): Alarm, weather, news, today's schedule, and top 3 priorities."""
        set_terminal_title(f"⏰ 06:00 AM MORNING ROUTINE - {USER_TITLE}")
        print("\n=======================================================")
        print(f"🌅 [PHASE 1: MORNING ROUTINE ACTIVATED] Time: {self.get_current_time().strftime('%I:%M:%S %p %Z')}")
        print("=======================================================")

        # 1. Ring alarm sound if bot_controller is available
        if self.bot_controller and hasattr(self.bot_controller, "alarm"):
            self.bot_controller.alarm.start_ringing()

        # 2. Desktop notification + Telegram alert with interactive inline buttons
        show_desktop_notification("🌅 06:00 AM Wake Up!", f"Good morning {USER_TITLE}! Time to rise and shine.")
        self.telegram.send_alarm_alert(
            title="🌅 Morning Alarm & Wake Up Briefing",
            text=f"Good morning {USER_TITLE}! Your day is beginning. Press below to dismiss or snooze."
        )

        # 3. Allow alarm to ring briefly or wait for dismissal
        if self.bot_controller and hasattr(self.bot_controller, "alarm"):
            time.sleep(3)
            self.bot_controller.alarm.stop_ringing()

        greeting = get_time_of_day_greeting()
        self.voice.speak(f"{greeting} {USER_TITLE}! It is 6:00 AM. Here is your morning briefing.")

        # 4. Weather Report
        try:
            weather = get_current_weather()
            weather_text = weather.get("spoken_text", "Weather forecast is updating.")
            self.voice.speak(weather_text)
        except Exception as e:
            logger.warning("[Scheduler Weather Error]: %s", e)

        # 5. Today's Calendar Schedule
        try:
            cal_events = self.db.get_calendar_events(day="today")
            if cal_events:
                cal_summary = f"You have {len(cal_events)} scheduled events today. "
                for idx, ev in enumerate(cal_events[:3], 1):
                    cal_summary += f"Event {idx}: {ev['title']} at {ev.get('start_time', 'today')}. "
                self.voice.speak(cal_summary)
            else:
                self.voice.speak("Your calendar is completely open for focused deep work today.")
        except Exception as e:
            logger.warning("[Scheduler Calendar Error]: %s", e)

        # 6. Top 3 Priorities
        try:
            top_tasks = self.db.get_top_priorities(limit=3)
            if top_tasks:
                task_summary = f"Here are your top {len(top_tasks)} priority tasks for today: "
                for idx, t in enumerate(top_tasks, 1):
                    task_summary += f"Priority {idx}: {t['title']}. "
                self.voice.speak(task_summary)
            else:
                self.voice.speak("You have no pending high priority tasks on your to-do list.")
        except Exception as e:
            logger.warning("[Scheduler Task Error]: %s", e)

        # 7. World News Briefing
        try:
            news_speech = get_morning_news_speech()
            self.voice.speak(news_speech)
        except Exception as e:
            logger.warning("[Scheduler News Error]: %s", e)

        # 8. Send Telegram Summary
        morning_telegram_msg = (
            f"🌅 <b>Good morning {USER_TITLE}!</b>\n\n"
            f"Here is your morning overview for today:\n\n"
            f"{get_calendar_events('today')}\n\n"
            f"{list_tasks('pending')}\n\n"
            f"Have a high-energy, victorious day ahead!"
        )
        self.telegram.send_proactive_message(morning_telegram_msg, parse_mode="HTML")

        set_terminal_title("🌅 Wake Up Bot - Monitoring")
        print("[Scheduler] Morning routine finished.\n")

    def trigger_midday_routine(self):
        """Phase 2 (01:00 PM): Task status check-in, hydration & break reminder."""
        set_terminal_title(f"☀️ 01:00 PM MIDDAY CHECK-IN - {USER_TITLE}")
        print("\n=======================================================")
        print(f"☀️ [PHASE 2: MIDDAY CHECK-IN ACTIVATED] Time: {self.get_current_time().strftime('%I:%M:%S %p %Z')}")
        print("=======================================================")

        pending_tasks = self.db.list_tasks(status="pending")
        completed_tasks = self.db.list_tasks(status="completed")

        speech = (
            f"Good afternoon {USER_TITLE}! Midday check-in time. "
            f"You have completed {len(completed_tasks)} tasks so far, with {len(pending_tasks)} pending items. "
            "Please remember to step away from the screen, stretch, and drink a tall glass of water. "
            "Recharge your focus for a productive afternoon!"
        )

        show_desktop_notification("💧 Midday Hydration & Task Check-In", f"You have {len(pending_tasks)} pending tasks. Stretch and drink water!")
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
        print("[Scheduler] Midday check-in finished.\n")

    def trigger_evening_routine(self):
        """Phase 3 (06:30 PM): Review completed tasks, carryover unfinished items, evening reminders."""
        set_terminal_title(f"🌆 06:30 PM EVENING WRAP-UP - {USER_TITLE}")
        print("\n=======================================================")
        print(f"🌆 [PHASE 3: EVENING WRAP-UP ACTIVATED] Time: {self.get_current_time().strftime('%I:%M:%S %p %Z')}")
        print("=======================================================")

        carried_count = self.db.carryover_unfinished_tasks()
        completed_today = self.db.list_tasks(status="completed")
        pending = self.db.list_tasks(status="pending")

        speech = (
            f"Good evening {USER_TITLE}! It is 6:30 PM, time for your evening wrap-up. "
            f"Fantastic effort today with {len(completed_today)} tasks completed. "
            f"{len(pending)} unfinished items have been carried over for your review. "
            "Time to shut down work applications and enjoy your evening."
        )

        show_desktop_notification("🌆 Evening Wrap-Up", f"Workday complete! {len(completed_today)} tasks finished. Enjoy your evening.")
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
        print("[Scheduler] Evening wrap-up finished.\n")

    def trigger_winddown_routine(self):
        """Phase 4 (10:00 PM): Review tomorrow's first morning event and log daily reflection prompt."""
        set_terminal_title(f"🌙 10:00 PM WIND-DOWN - {USER_TITLE}")
        print("\n=======================================================")
        print(f"🌙 [PHASE 4: WIND-DOWN ROUTINE ACTIVATED] Time: {self.get_current_time().strftime('%I:%M:%S %p %Z')}")
        print("=======================================================")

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
        print("[Scheduler] Wind-down routine finished.\n")

    # ---------------- Schedule Evaluation & Next Routine Timing ----------------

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

        # Check today's routines
        for name, h, m in self.get_all_routine_times_for_date(today):
            target = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if target > now:
                delta = (target - now).total_seconds()
                return name, target, delta

        # If all today's routines have passed, first routine tomorrow is 6:00 AM
        tomorrow = today + timedelta(days=1)
        target_tom = now.replace(
            year=tomorrow.year,
            month=tomorrow.month,
            day=tomorrow.day,
            hour=MORNING_ROUTINE_HOUR,
            minute=MORNING_ROUTINE_MINUTE,
            second=0,
            microsecond=0
        )
        delta = (target_tom - now).total_seconds()
        return "Morning Routine (Alarm & Briefing)", target_tom, delta

    # ---------------- Precision Fallback Scheduler Loop ----------------

    def _start_fallback_loop(self):
        """Fallback thread that monitors the 4 daily times when APScheduler is not installed."""
        def _loop():
            logger.info("[Scheduler Fallback] Running precision background timer monitor.")
            last_triggered_key = ""

            while not self._stop_event.is_set():
                now = self.get_current_time()
                current_key = f"{now.date()}_{now.hour}_{now.minute}"

                if current_key != last_triggered_key:
                    # Check morning
                    if now.hour == MORNING_ROUTINE_HOUR and now.minute == MORNING_ROUTINE_MINUTE:
                        last_triggered_key = current_key
                        self.trigger_morning_routine()
                    # Check midday
                    elif now.hour == MIDDAY_ROUTINE_HOUR and now.minute == MIDDAY_ROUTINE_MINUTE:
                        last_triggered_key = current_key
                        self.trigger_midday_routine()
                    # Check evening
                    elif now.hour == EVENING_ROUTINE_HOUR and now.minute == EVENING_ROUTINE_MINUTE:
                        last_triggered_key = current_key
                        self.trigger_evening_routine()
                    # Check winddown
                    elif now.hour == WINDDOWN_ROUTINE_HOUR and now.minute == WINDDOWN_ROUTINE_MINUTE:
                        last_triggered_key = current_key
                        self.trigger_winddown_routine()

                # Sleep in short increments to respond quickly to shutdowns
                for _ in range(15):
                    if self._stop_event.is_set():
                        break
                    time.sleep(1)

        self._fallback_thread = threading.Thread(target=_loop, daemon=True, name="SchedulerFallbackThread")
        self._fallback_thread.start()


# Singleton accessor
def get_scheduler(bot_controller=None) -> MultiPhaseScheduler:
    """Returns a MultiPhaseScheduler instance."""
    return MultiPhaseScheduler(bot_controller=bot_controller)
