"""Local SQLite Database Layer for Jad-Bot: tasks, calendar, notes, habit logs, alarm persistence, and memory."""
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Dict, Iterator, List, Optional, Tuple
from zoneinfo import ZoneInfo

from src.core.config import DATABASE_PATH, TIMEZONE


def _parse_time_sort_key(time_str: Optional[str]) -> Tuple[int, int, str]:
    """Converts '10:00 AM', '02:30 PM', or '14:30' into a chronological sort key."""
    if not time_str:
        return (24, 0, "")
    raw = time_str.strip().upper()
    m = re.match(r"^(\d{1,2}):(\d{2})(?:\s*(AM|PM))?$", raw)
    if not m:
        return (23, 59, raw)
    hour = int(m.group(1))
    minute = int(m.group(2))
    ampm = m.group(3)
    if ampm == "PM" and hour < 12:
        hour += 12
    elif ampm == "AM" and hour == 12:
        hour = 0
    return (hour, minute, raw)


class DatabaseManager:
    """Thread-safe SQLite database manager for Jad-Bot personal life assistant."""

    _instances: Dict[str, "DatabaseManager"] = {}
    _lock = threading.Lock()

    def __new__(cls, db_path: Optional[str] = None):
        resolved_path = os.path.abspath(db_path or DATABASE_PATH)
        with cls._lock:
            inst = cls._instances.get(resolved_path)
            if inst is None:
                inst = super(DatabaseManager, cls).__new__(cls)
                inst._initialized = False
                cls._instances[resolved_path] = inst
            return inst

    def __init__(self, db_path: Optional[str] = None):
        if getattr(self, "_initialized", False):
            return

        self.db_path = os.path.abspath(db_path or DATABASE_PATH)
        db_dir = os.path.dirname(self.db_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)

        self._db_lock = threading.Lock()
        self._init_db()
        self._seed_default_data_if_empty()
        self._initialized = True

    @classmethod
    def reset_instances(cls, db_path: Optional[str] = None) -> None:
        """Clears cached singleton instance(s), primarily for test cleanup."""
        with cls._lock:
            if db_path is None:
                cls._instances.clear()
            else:
                cls._instances.pop(os.path.abspath(db_path), None)

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        """Creates a SQLite connection, yields it, commits or rolls back, and always closes it."""
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _now_dt(self) -> datetime:
        try:
            return datetime.now(ZoneInfo(TIMEZONE))
        except Exception:
            return datetime.now()

    def _now_iso(self) -> str:
        """Returns current timestamp in GMT+5:30 formatted as ISO-8601."""
        return self._now_dt().isoformat()

    def _today_date_str(self) -> str:
        """Returns current date in YYYY-MM-DD for GMT+5:30."""
        return self._now_dt().strftime("%Y-%m-%d")

    def _resolve_date_str(self, day_input: Optional[str]) -> str:
        clean = (day_input or "today").strip().lower()
        now_dt = self._now_dt()
        if clean in ("today", "current", ""):
            return now_dt.strftime("%Y-%m-%d")
        if clean == "tomorrow":
            return (now_dt + timedelta(days=1)).strftime("%Y-%m-%d")
        return clean

    def _init_db(self) -> None:
        """Initializes database tables with optimal indexes."""
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()

                # 1. Tasks / To-Dos
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS tasks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT NOT NULL,
                        priority TEXT NOT NULL DEFAULT 'medium',
                        due_date TEXT NOT NULL DEFAULT 'today',
                        status TEXT NOT NULL DEFAULT 'pending',
                        created_at TEXT NOT NULL,
                        completed_at TEXT
                    );
                """)
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_date);")

                # 2. Calendar Events
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS calendar_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT NOT NULL,
                        day TEXT NOT NULL,
                        start_time TEXT,
                        end_time TEXT,
                        description TEXT,
                        created_at TEXT NOT NULL
                    );
                """)
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_calendar_day ON calendar_events(day);")

                # 3. Notes, Reflections, and Habit Logs
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS notes_and_reflections (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        content TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT 'reflection',
                        created_at TEXT NOT NULL
                    );
                """)
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_notes_cat ON notes_and_reflections(category);")

                # 4. User Facts & Persistent Memory
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS user_facts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL DEFAULT 'general',
                        key TEXT UNIQUE NOT NULL,
                        value TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                """)
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_facts_cat ON user_facts(category);")

                # 5. Short-term Chat History
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS chat_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        role TEXT NOT NULL,
                        content TEXT NOT NULL,
                        channel TEXT NOT NULL DEFAULT 'cli',
                        timestamp TEXT NOT NULL
                    );
                """)

                # 6. Persistent Alarm Settings & Snooze State
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS alarm_settings (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        custom_hour INTEGER,
                        custom_minute INTEGER,
                        snooze_until TEXT,
                        last_triggered_key TEXT,
                        updated_at TEXT NOT NULL
                    );
                """)
                cursor.execute(
                    """
                    INSERT OR IGNORE INTO alarm_settings (id, custom_hour, custom_minute, snooze_until, last_triggered_key, updated_at)
                    VALUES (1, NULL, NULL, NULL, NULL, ?);
                    """,
                    (self._now_iso(),),
                )

    def _seed_default_data_if_empty(self) -> None:
        """Populates initial sample tasks and calendar entries if database is completely new."""
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM tasks;")
                count_tasks = cursor.fetchone()[0]

                if count_tasks == 0:
                    now = self._now_iso()
                    today = self._today_date_str()
                    sample_tasks = [
                        ("Review daily project roadmap and commit updates", "high", today, "pending", now),
                        ("Complete 30-minute afternoon workout / walk", "medium", today, "pending", now),
                        ("Hydrate and drink at least 2.5 liters of water", "high", today, "pending", now),
                    ]
                    cursor.executemany(
                        "INSERT INTO tasks (title, priority, due_date, status, created_at) VALUES (?, ?, ?, ?, ?);",
                        sample_tasks,
                    )

                cursor.execute("SELECT COUNT(*) FROM calendar_events;")
                count_events = cursor.fetchone()[0]
                if count_events == 0:
                    now = self._now_iso()
                    today = self._today_date_str()
                    sample_events = [
                        ("Morning Architecture Standup", today, "10:00 AM", "10:30 AM", "Sync with team on Jad-Bot roadmap", now),
                        ("Deep Work Session: Python Agent", today, "02:00 PM", "04:30 PM", "Core feature implementation", now),
                        ("Daily Evening Review & Reflection", today, "06:30 PM", "07:00 PM", "Review tasks and plan tomorrow", now),
                    ]
                    cursor.executemany(
                        "INSERT INTO calendar_events (title, day, start_time, end_time, description, created_at) VALUES (?, ?, ?, ?, ?, ?);",
                        sample_events,
                    )

    # ---------------- Persistent Alarm Settings ----------------

    def get_alarm_settings(self) -> Dict[str, Any]:
        """Retrieves persisted custom alarm time, snooze target, and last triggered key."""
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM alarm_settings WHERE id = 1;")
                row = cursor.fetchone()
                if not row:
                    return {
                        "custom_hour": None,
                        "custom_minute": None,
                        "snooze_until": None,
                        "last_triggered_key": None,
                    }
                return dict(row)

    def set_custom_alarm(self, hour: Optional[int], minute: Optional[int]) -> None:
        """Persists custom alarm hour & minute (or None to reset to default)."""
        now = self._now_iso()
        with self._db_lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    UPDATE alarm_settings
                    SET custom_hour = ?, custom_minute = ?, updated_at = ?
                    WHERE id = 1;
                    """,
                    (hour, minute, now),
                )

    def set_snooze_until(self, snooze_until_iso: Optional[str]) -> None:
        """Persists or clears an active snooze timestamp."""
        now = self._now_iso()
        with self._db_lock:
            with self._get_connection() as conn:
                conn.execute(
                    "UPDATE alarm_settings SET snooze_until = ?, updated_at = ? WHERE id = 1;",
                    (snooze_until_iso, now),
                )

    def set_last_triggered_alarm_key(self, trigger_key: str) -> None:
        """Records last fired alarm key (e.g. '2026-11-29_06_30') to avoid duplicate firing."""
        now = self._now_iso()
        with self._db_lock:
            with self._get_connection() as conn:
                conn.execute(
                    "UPDATE alarm_settings SET last_triggered_key = ?, updated_at = ? WHERE id = 1;",
                    (trigger_key, now),
                )

    # ---------------- Task Management Methods ----------------

    def add_task(self, title: str, priority: str = "medium", due_date: str = "today") -> Dict[str, Any]:
        """Inserts a new task and returns its dictionary representation."""
        clean_title = title.strip()
        clean_priority = priority.strip().lower() if priority else "medium"
        if clean_priority not in ("high", "medium", "low"):
            clean_priority = "medium"

        clean_due = self._resolve_date_str(due_date)
        now = self._now_iso()

        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO tasks (title, priority, due_date, status, created_at) VALUES (?, ?, ?, 'pending', ?);",
                    (clean_title, clean_priority, clean_due, now),
                )
                task_id = cursor.lastrowid

        return {
            "id": task_id,
            "title": clean_title,
            "priority": clean_priority,
            "due_date": clean_due,
            "status": "pending",
            "created_at": now,
        }

    def list_tasks(self, status: str = "pending") -> List[Dict[str, Any]]:
        """Lists tasks filtered by status ('pending', 'completed', or 'all')."""
        status_filter = status.strip().lower() if status else "pending"

        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                if status_filter in ("all", "*"):
                    cursor.execute("SELECT * FROM tasks ORDER BY id DESC;")
                else:
                    cursor.execute(
                        "SELECT * FROM tasks WHERE status = ? ORDER BY CASE priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id ASC;",
                        (status_filter,),
                    )
                rows = cursor.fetchall()
                return [dict(row) for row in rows]

    def complete_task(self, task_id: int) -> bool:
        """Marks a pending task as completed."""
        now = self._now_iso()
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE tasks SET status = 'completed', completed_at = ? WHERE id = ? AND status != 'completed';",
                    (now, task_id),
                )
                return cursor.rowcount > 0

    def carryover_unfinished_tasks(self) -> int:
        """Carries over pending tasks from past dates to today."""
        today = self._today_date_str()
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE tasks SET due_date = ? WHERE status = 'pending' AND due_date < ?;",
                    (today, today),
                )
                return cursor.rowcount

    def get_top_priorities(self, limit: int = 3) -> List[Dict[str, Any]]:
        """Returns the top priority pending tasks."""
        safe_limit = max(1, min(int(limit), 50))
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT * FROM tasks
                    WHERE status = 'pending'
                    ORDER BY CASE priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id ASC
                    LIMIT ?;
                    """,
                    (safe_limit,),
                )
                return [dict(row) for row in cursor.fetchall()]

    # ---------------- Calendar Methods ----------------

    def add_calendar_event(
        self,
        title: str,
        day: str,
        start_time: str = "",
        end_time: str = "",
        description: str = "",
    ) -> Dict[str, Any]:
        """Creates a calendar event in the database."""
        target_day = self._resolve_date_str(day)
        now = self._now_iso()
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO calendar_events (title, day, start_time, end_time, description, created_at)
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (title.strip(), target_day, start_time.strip(), end_time.strip(), description.strip(), now),
                )
                event_id = cursor.lastrowid

        return {
            "id": event_id,
            "title": title.strip(),
            "day": target_day,
            "start_time": start_time.strip(),
            "end_time": end_time.strip(),
            "description": description.strip(),
        }

    def get_calendar_events(self, day: str = "today") -> List[Dict[str, Any]]:
        """Retrieves calendar events for a specific day ('today', 'tomorrow', or 'YYYY-MM-DD') sorted chronologically."""
        clean_day = day.strip().lower() if day else "today"
        target_day = self._resolve_date_str(clean_day)

        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM calendar_events WHERE day = ? OR day = ?;",
                    (clean_day, target_day),
                )
                rows = [dict(row) for row in cursor.fetchall()]
                rows.sort(key=lambda r: _parse_time_sort_key(r.get("start_time")))
                return rows

    # ---------------- Notes, Reflections, and Habit Logs ----------------

    def log_note_or_reflection(self, content: str, category: str = "reflection") -> Dict[str, Any]:
        """Logs a note, daily reflection, or habit progress entry."""
        clean_content = content.strip()
        clean_cat = category.strip().lower() if category else "reflection"
        now = self._now_iso()

        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO notes_and_reflections (content, category, created_at) VALUES (?, ?, ?);",
                    (clean_content, clean_cat, now),
                )
                note_id = cursor.lastrowid

        return {
            "id": note_id,
            "content": clean_content,
            "category": clean_cat,
            "created_at": now,
        }

    def get_recent_reflections(self, limit: int = 5, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """Retrieves recent reflections or notes."""
        safe_limit = max(1, min(int(limit), 100))
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                if category:
                    cursor.execute(
                        "SELECT * FROM notes_and_reflections WHERE category = ? ORDER BY id DESC LIMIT ?;",
                        (category.strip().lower(), safe_limit),
                    )
                else:
                    cursor.execute(
                        "SELECT * FROM notes_and_reflections ORDER BY id DESC LIMIT ?;",
                        (safe_limit,),
                    )
                return [dict(row) for row in cursor.fetchall()]

    # ---------------- User Facts & Persistent Memory ----------------

    def set_user_fact(self, key: str, value: str, category: str = "general") -> None:
        """Inserts or updates a user fact in persistent memory."""
        now = self._now_iso()
        clean_key = key.strip().lower()
        clean_val = value.strip()
        clean_cat = category.strip().lower()

        with self._db_lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO user_facts (category, key, value, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        category = excluded.category,
                        value = excluded.value,
                        updated_at = excluded.updated_at;
                    """,
                    (clean_cat, clean_key, clean_val, now),
                )

    def get_user_facts(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """Retrieves user facts, optionally filtered by category."""
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                if category:
                    cursor.execute(
                        "SELECT * FROM user_facts WHERE category = ? ORDER BY key ASC;",
                        (category.strip().lower(),),
                    )
                else:
                    cursor.execute("SELECT * FROM user_facts ORDER BY category ASC, key ASC;")
                return [dict(row) for row in cursor.fetchall()]

    # ---------------- Chat History ----------------

    def add_chat_message(self, role: str, content: str, channel: str = "cli") -> None:
        """Logs a single conversation turn."""
        now = self._now_iso()
        with self._db_lock:
            with self._get_connection() as conn:
                conn.execute(
                    "INSERT INTO chat_history (role, content, channel, timestamp) VALUES (?, ?, ?, ?);",
                    (role.strip().lower(), content.strip(), channel.strip().lower(), now),
                )

    def get_recent_chat_history(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Returns the most recent chat turns ordered chronologically."""
        safe_limit = max(1, min(int(limit), 100))
        with self._db_lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT role, content, channel, timestamp FROM chat_history ORDER BY id DESC LIMIT ?;",
                    (safe_limit,),
                )
                rows = cursor.fetchall()
                return [dict(row) for row in reversed(rows)]


def get_db(db_path: Optional[str] = None) -> DatabaseManager:
    """Returns the DatabaseManager instance for the specified (or default) path."""
    return DatabaseManager(db_path)
