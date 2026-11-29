"""Reminder Service: Persists timed reminders in SQLite with APScheduler or Timer fallback."""
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Callable, Dict, Iterator, List, Optional
from zoneinfo import ZoneInfo

try:
    from apscheduler.schedulers.background import BackgroundScheduler  # type: ignore
    from apscheduler.triggers.date import DateTrigger  # type: ignore
    HAS_APSCHEDULER = True
except ImportError:
    BackgroundScheduler = None
    DateTrigger = None
    HAS_APSCHEDULER = False

try:
    from src.core.config import REMINDERS_DB_PATH, TIMEZONE
except ImportError:
    REMINDERS_DB_PATH = "jad_reminders.db"
    TIMEZONE = "Asia/Kolkata"

logger = logging.getLogger("JadBot.Reminders")


class ReminderService:
    """Manages one-shot timed reminders with clean persistence and shutdown."""

    def __init__(self, db_path: Optional[str] = None, alert_callback: Optional[Callable] = None):
        self.db_path = os.path.abspath(db_path or REMINDERS_DB_PATH)
        db_dir = os.path.dirname(self.db_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)

        self.tz = ZoneInfo(TIMEZONE)
        self.alert_callback = alert_callback
        self._timers_lock = threading.Lock()
        self._timers: Dict[str, threading.Timer] = {}
        self._stopped = threading.Event()

        self.scheduler = None
        if HAS_APSCHEDULER and BackgroundScheduler is not None:
            self.scheduler = BackgroundScheduler(timezone=self.tz)
            self.scheduler.start()

        self._init_db()
        self._load_pending_reminders()

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _now(self) -> datetime:
        try:
            return datetime.now(self.tz)
        except Exception:
            return datetime.now()

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_text TEXT NOT NULL,
                    due_time TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );
            """)

    def _schedule_job(self, reminder_id: int, task_text: str, run_at: datetime) -> None:
        if self._stopped.is_set():
            return
        job_id = f"reminder_{reminder_id}"
        target_dt = run_at if run_at.tzinfo is not None else run_at.replace(tzinfo=self.tz)

        if self.scheduler is not None and DateTrigger is not None:
            self.scheduler.add_job(
                self._trigger_reminder,
                trigger=DateTrigger(run_date=target_dt),
                args=[reminder_id, task_text],
                id=job_id,
                replace_existing=True,
            )
            return

        delay = max(0.05, (target_dt - self._now()).total_seconds())
        with self._timers_lock:
            existing = self._timers.pop(job_id, None)
            if existing:
                existing.cancel()
            timer = threading.Timer(delay, self._trigger_reminder, args=[reminder_id, task_text])
            timer.daemon = True
            self._timers[job_id] = timer
            timer.start()

    def add_reminder(self, task_text: str, due_datetime: datetime) -> int:
        clean_text = str(task_text or "").strip()[:300]
        if not clean_text:
            raise ValueError("Reminder task text cannot be empty.")

        due_dt = due_datetime if due_datetime.tzinfo is not None else due_datetime.replace(tzinfo=self.tz)
        created_at = self._now().isoformat()
        due_time_str = due_dt.isoformat()

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO reminders (task_text, due_time, status, created_at) VALUES (?, ?, 'pending', ?)",
                (clean_text, due_time_str, created_at),
            )
            reminder_id = int(cursor.lastrowid)

        self._schedule_job(reminder_id, clean_text, due_dt)
        return reminder_id

    def list_pending_reminders(self) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM reminders WHERE status = 'pending' ORDER BY due_time ASC")
            return [dict(row) for row in cursor.fetchall()]

    def complete_reminder(self, reminder_id: int) -> None:
        with self._get_connection() as conn:
            conn.execute("UPDATE reminders SET status = 'completed' WHERE id = ?", (int(reminder_id),))

        job_id = f"reminder_{reminder_id}"
        if self.scheduler is not None:
            try:
                if self.scheduler.get_job(job_id):
                    self.scheduler.remove_job(job_id)
            except Exception:
                pass
        with self._timers_lock:
            t = self._timers.pop(job_id, None)
            if t:
                t.cancel()

    def _load_pending_reminders(self) -> None:
        pending = self.list_pending_reminders()
        now = self._now()
        for rem in pending:
            try:
                due_time = datetime.fromisoformat(rem["due_time"])
                if due_time.tzinfo is None:
                    due_time = due_time.replace(tzinfo=self.tz)
                if due_time > now:
                    self._schedule_job(rem["id"], rem["task_text"], due_time)
                else:
                    # Defer missed reminder asynchronously rather than blocking __init__
                    t = threading.Timer(0.2, self._trigger_reminder, args=[rem["id"], rem["task_text"]])
                    t.daemon = True
                    with self._timers_lock:
                        self._timers[f"reminder_{rem['id']}"] = t
                    t.start()
            except Exception as exc:
                logger.debug("[Reminder Load Notice]: %s", exc)

    def _trigger_reminder(self, reminder_id: int, task_text: str) -> None:
        if self._stopped.is_set():
            return
        self.complete_reminder(reminder_id)
        if self.alert_callback:
            try:
                self.alert_callback(reminder_id, task_text)
            except Exception as exc:
                logger.warning("[Reminder Callback Error]: %s", exc)

    def shutdown(self) -> None:
        """Stops pending timers and shuts down APScheduler cleanly."""
        self._stopped.set()
        with self._timers_lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()
        if self.scheduler is not None and self.scheduler.running:
            try:
                self.scheduler.shutdown(wait=False)
            except Exception:
                pass
