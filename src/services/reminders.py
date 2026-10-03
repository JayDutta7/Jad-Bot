import sqlite3
import os
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger

class ReminderService:
    def __init__(self, db_path="jad_reminders.db", alert_callback=None):
        self.db_path = db_path
        self.alert_callback = alert_callback
        self.scheduler = BackgroundScheduler()
        self.scheduler.start()
        self._init_db()
        self._load_pending_reminders()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_text TEXT NOT NULL,
                    due_time TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );
            """)
            conn.commit()

    def add_reminder(self, task_text: str, due_datetime: datetime) -> int:
        created_at = datetime.now().isoformat()
        due_time_str = due_datetime.isoformat()
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO reminders (task_text, due_time, status, created_at) VALUES (?, ?, 'pending', ?)",
                (task_text, due_time_str, created_at)
            )
            conn.commit()
            reminder_id = cursor.lastrowid

        self.scheduler.add_job(
            self._trigger_reminder,
            trigger=DateTrigger(run_date=due_datetime),
            args=[reminder_id, task_text],
            id=f"reminder_{reminder_id}"
        )
        return reminder_id

    def list_pending_reminders(self) -> list[dict]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM reminders WHERE status = 'pending' ORDER BY due_time ASC"
            )
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def complete_reminder(self, reminder_id: int):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE reminders SET status = 'completed' WHERE id = ?",
                (reminder_id,)
            )
            conn.commit()
            
        job_id = f"reminder_{reminder_id}"
        if self.scheduler.get_job(job_id):
            self.scheduler.remove_job(job_id)

    def _load_pending_reminders(self):
        pending = self.list_pending_reminders()
        now = datetime.now()
        for rem in pending:
            due_time = datetime.fromisoformat(rem['due_time'])
            if due_time > now:
                self.scheduler.add_job(
                    self._trigger_reminder,
                    trigger=DateTrigger(run_date=due_time),
                    args=[rem['id'], rem['task_text']],
                    id=f"reminder_{rem['id']}"
                )
            else:
                # Trigger immediately if missed
                self._trigger_reminder(rem['id'], rem['task_text'])

    def _trigger_reminder(self, reminder_id: int, task_text: str):
        self.complete_reminder(reminder_id)
        if self.alert_callback:
            self.alert_callback(reminder_id, task_text)
