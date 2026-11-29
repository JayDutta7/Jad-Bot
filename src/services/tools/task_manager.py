"""Agent Callable Tools for Jad-Bot: Task management, Calendar, Notes, and Reflections.

These tools are exposed to the Gemini Agent via function calling schemas
and can also be invoked directly by CLI commands, web handlers, and scheduled routines.
"""
import logging
import os
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

from src.core.config import TIMEZONE
from src.data.database import get_db

logger = logging.getLogger("JadBot.Tools")


def add_task(title: str, priority: str = "medium", due_date: str = "today") -> str:
    """Add a new task or to-do item to the database.

    Args:
        title (str): The concise title or description of the task to be done.
        priority (str): Priority level for the task. Must be 'high', 'medium', or 'low'. Defaults to 'medium'.
        due_date (str): Target due date for the task. Can be 'today', 'tomorrow', or a date in 'YYYY-MM-DD' format. Defaults to 'today'.

    Returns:
        str: A formatted confirmation message with the created task details.
    """
    if not isinstance(title, str) or not title.strip():
        return "Error: Task title cannot be empty."

    clean_title = title.strip()[:300]
    priority_clean = priority.strip().lower() if isinstance(priority, str) and priority else "medium"
    if priority_clean not in ("high", "medium", "low"):
        priority_clean = "medium"

    due_clean = due_date.strip().lower() if isinstance(due_date, str) and due_date else "today"

    db = get_db()
    task = db.add_task(title=clean_title, priority=priority_clean, due_date=due_clean)

    return (
        f"✅ Task #{task['id']} added successfully: '{task['title']}' "
        f"[Priority: {task['priority'].upper()}, Due: {task['due_date']}]."
    )


def list_tasks(status: str = "pending") -> str:
    """Retrieve and list tasks from the database based on their current status.

    Args:
        status (str): The filter status of the tasks. Options: 'pending' (default), 'completed', or 'all'.

    Returns:
        str: A clean, formatted list of matching tasks, including IDs, titles, priorities, and due dates.
    """
    db = get_db()
    clean_status = status.strip().lower() if isinstance(status, str) and status else "pending"
    if clean_status not in ("pending", "completed", "all"):
        clean_status = "pending"
    tasks = db.list_tasks(status=clean_status)

    if not tasks:
        if clean_status == "completed":
            return "No completed tasks found in your archive."
        elif clean_status == "all":
            return "No tasks found in your to-do list."
        else:
            return "You have no pending tasks right now. All caught up!"

    lines = [f"📋 Your {clean_status.capitalize()} Tasks ({len(tasks)} items):"]
    for t in tasks:
        icon = "✅" if t.get("status") == "completed" else "⏳"
        p_badge = f"[{t.get('priority', 'medium').upper()}]"
        lines.append(f"  {icon} #{t['id']} {t['title']} {p_badge} (Due: {t.get('due_date', 'today')})")

    return "\n".join(lines)


def complete_task(task_id: int) -> str:
    """Mark a task as completed by its ID.

    Args:
        task_id (int): The numeric ID of the task to complete.

    Returns:
        str: Status message indicating whether the task was marked completed.
    """
    db = get_db()
    if isinstance(task_id, bool):
        return f"Error: Invalid task ID '{task_id}'."
    try:
        t_id = int(task_id)
    except (ValueError, TypeError):
        return f"Error: Invalid task ID '{task_id}'."

    success = db.complete_task(t_id)
    if success:
        return f"🎉 Task #{t_id} marked as completed!"
    return f"Task #{t_id} was not found or already completed."


def get_calendar_events(day: str = "today") -> str:
    """Retrieve scheduled calendar events and appointments for a specified day.

    Checks Google Calendar if credentials are provided; otherwise falls back gracefully
    to the local SQLite calendar database without crashing.

    Args:
        day (str): The day to inspect. Can be 'today', 'tomorrow', or a date in 'YYYY-MM-DD' format. Defaults to 'today'.

    Returns:
        str: A formatted schedule list of all events and meetings for that day.
    """
    clean_day = day.strip().lower() if isinstance(day, str) and day else "today"

    google_events = _try_fetch_google_calendar_events(clean_day)
    if google_events is not None:
        return google_events

    db = get_db()
    events = db.get_calendar_events(day=clean_day)

    day_label = clean_day.capitalize() if clean_day in ("today", "tomorrow") else clean_day
    if not events:
        return f"📅 No Calendar events or meetings scheduled for {day_label}."

    lines = [f"📅 Scheduled Calendar Events for {day_label} ({len(events)} events):"]
    for idx, e in enumerate(events, 1):
        time_slot = f"{e.get('start_time') or 'All Day'}"
        if e.get("end_time"):
            time_slot += f" - {e['end_time']}"
        desc = f" ({e['description']})" if e.get("description") else ""
        lines.append(f"  {idx}. [{time_slot}] {e['title']}{desc}")

    return "\n".join(lines)


def log_note_or_reflection(content: str) -> str:
    """Log a personal note, evening reflection, gratitude entry, or habit update.

    Args:
        content (str): The text content of the reflection, note, or daily observation.

    Returns:
        str: Confirmation message that the reflection or note was successfully recorded.
    """
    if not isinstance(content, str) or not content.strip():
        return "Error: Note or reflection content cannot be empty."

    db = get_db()
    result = db.log_note_or_reflection(content=content.strip()[:2000], category="reflection")
    return f"📝 Reflection logged at {result['created_at'][:16].replace('T', ' ')}: '{result['content']}'"


def _try_fetch_google_calendar_events(day: str) -> Optional[str]:
    """Graceful Google Calendar API lookup with fallback to local SQLite DB."""
    cred_file = os.environ.get("GOOGLE_CALENDAR_CREDENTIALS", "credentials.json")
    token_path = os.environ.get("GOOGLE_CALENDAR_TOKEN", "token.json")
    if not (os.path.exists(cred_file) and os.path.exists(token_path)):
        logger.debug("[Google Calendar] Credentials or token not found. Using local database fallback.")
        return None

    try:
        from googleapiclient.discovery import build  # type: ignore
        from google.oauth2.credentials import Credentials  # type: ignore

        creds = Credentials.from_authorized_user_file(
            token_path, ["https://www.googleapis.com/auth/calendar.readonly"]
        )
        if not creds or not creds.valid:
            return None

        tz = ZoneInfo(TIMEZONE)
        now_dt = datetime.now(tz)
        if day == "tomorrow":
            target_date = (now_dt + timedelta(days=1)).date()
        elif day in ("today", "current", ""):
            target_date = now_dt.date()
        else:
            target_date = datetime.strptime(day, "%Y-%m-%d").date()

        start_dt = datetime.combine(target_date, datetime.min.time(), tzinfo=tz)
        end_dt = start_dt + timedelta(days=1)

        service = build("calendar", "v3", credentials=creds)
        events_result = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=start_dt.isoformat(),
                timeMax=end_dt.isoformat(),
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        items = events_result.get("items", [])
        day_label = day.capitalize() if day in ("today", "tomorrow") else target_date.isoformat()
        if not items:
            return f"📅 No Calendar events or meetings scheduled for {day_label}."

        lines = [f"📅 Scheduled Calendar Events for {day_label} ({len(items)} events):"]
        for idx, ev in enumerate(items, 1):
            start_raw = ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date") or "All Day"
            summary = ev.get("summary", "Untitled Event")
            lines.append(f"  {idx}. [{start_raw}] {summary}")
        return "\n".join(lines)
    except Exception as e:
        logger.warning("[Google Calendar Fallback]: %s. Falling back to local calendar DB.", e)
        return None


# ---------------- Schema Definitions for Gemini Function Calling ----------------

AGENT_TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "name": "add_task",
        "description": "Add a new to-do task with a title, priority level (high/medium/low), and due date.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "The description or action title of the task to be completed.",
                },
                "priority": {
                    "type": "string",
                    "description": "Priority: 'high', 'medium', or 'low'. Defaults to 'medium'.",
                    "enum": ["high", "medium", "low"],
                },
                "due_date": {
                    "type": "string",
                    "description": "Target completion date: 'today', 'tomorrow', or 'YYYY-MM-DD'. Defaults to 'today'.",
                },
            },
            "required": ["title"],
        },
    },
    {
        "name": "list_tasks",
        "description": "List tasks filtered by status ('pending', 'completed', or 'all').",
        "parameters": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "The filter status: 'pending' (default), 'completed', or 'all'.",
                    "enum": ["pending", "completed", "all"],
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_calendar_events",
        "description": "Retrieve scheduled appointments and calendar events for a specific day ('today', 'tomorrow', or 'YYYY-MM-DD').",
        "parameters": {
            "type": "object",
            "properties": {
                "day": {
                    "type": "string",
                    "description": "The target day to check: 'today', 'tomorrow', or 'YYYY-MM-DD'. Defaults to 'today'.",
                }
            },
            "required": [],
        },
    },
    {
        "name": "log_note_or_reflection",
        "description": "Log a daily reflection, journal note, habit update, or personal observation.",
        "parameters": {
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "The reflection text or note to be recorded.",
                }
            },
            "required": ["content"],
        },
    },
]

AGENT_TOOLS: Dict[str, Callable[..., str]] = {
    "add_task": add_task,
    "list_tasks": list_tasks,
    "complete_task": complete_task,
    "get_calendar_events": get_calendar_events,
    "log_note_or_reflection": log_note_or_reflection,
}

AGENT_TOOL_ALLOWED_ARGS: Dict[str, set] = {
    "add_task": {"title", "priority", "due_date"},
    "list_tasks": {"status"},
    "complete_task": {"task_id"},
    "get_calendar_events": {"day"},
    "log_note_or_reflection": {"content"},
}
