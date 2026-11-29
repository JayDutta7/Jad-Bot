"""Google Calendar API Service with modern UTC timestamps and restricted token file permissions."""
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List

logger = logging.getLogger("JadBot.Calendar")

SCOPES = ["https://www.googleapis.com/auth/calendar"]


class CalendarService:
    """Integrates optional Google Calendar OAuth client gracefully."""

    def __init__(self, token_file: str = "token.json", creds_file: str = "credentials.json"):
        self.creds = None
        self.service = None

        try:
            from google.auth.transport.requests import Request  # type: ignore
            from google.oauth2.credentials import Credentials  # type: ignore
            from google_auth_oauthlib.flow import InstalledAppFlow  # type: ignore
            from googleapiclient.discovery import build  # type: ignore
        except ImportError:
            logger.debug("Google Calendar client libraries not installed; service inactive.")
            return

        if os.path.exists(token_file):
            try:
                self.creds = Credentials.from_authorized_user_file(token_file, SCOPES)
            except Exception as exc:
                logger.warning("Failed loading token file: %s", exc)
                self.creds = None

        if not self.creds or not self.creds.valid:
            if self.creds and self.creds.expired and self.creds.refresh_token:
                try:
                    self.creds.refresh(Request())
                except Exception as exc:
                    logger.warning("Failed to refresh token: %s", exc)
                    self.creds = None

            if not self.creds:
                if not os.path.exists(creds_file):
                    logger.info("Google Calendar credentials not found at %s; offline local calendar active.", creds_file)
                else:
                    try:
                        flow = InstalledAppFlow.from_client_secrets_file(creds_file, SCOPES)
                        self.creds = flow.run_local_server(port=0)
                        fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                        with os.fdopen(fd, "w", encoding="utf-8") as token:
                            token.write(self.creds.to_json())
                    except Exception as exc:
                        logger.error("Failed to initialize Google Calendar OAuth: %s", exc)

        if self.creds:
            try:
                self.service = build("calendar", "v3", credentials=self.creds)
            except Exception as exc:
                logger.warning("Failed to construct calendar client: %s", exc)

    def list_upcoming_events(self, max_results: int = 5) -> List[Dict[str, Any]]:
        if not self.service:
            return [{"error": "Google Calendar not configured."}]

        safe_max = max(1, min(int(max_results), 50))
        try:
            now = datetime.now(timezone.utc).isoformat()
            events_result = (
                self.service.events()
                .list(
                    calendarId="primary",
                    timeMin=now,
                    maxResults=safe_max,
                    singleEvents=True,
                    orderBy="startTime",
                )
                .execute()
            )
            events = events_result.get("items", [])

            result: List[Dict[str, Any]] = []
            for event in events:
                start = event.get("start", {}).get("dateTime") or event.get("start", {}).get("date")
                result.append({
                    "summary": event.get("summary", "No Title"),
                    "start": start,
                    "description": event.get("description", ""),
                })
            return result
        except Exception as exc:
            logger.error("Error fetching calendar events: %s", exc)
            return [{"error": "Failed to fetch calendar events."}]

    def create_event(self, summary: str, start_time: str, end_time: str, description: str = "") -> Dict[str, Any]:
        if not self.service:
            return {"error": "Google Calendar not configured."}

        event = {
            "summary": str(summary)[:200],
            "description": str(description)[:1000],
            "start": {"dateTime": start_time, "timeZone": "UTC"},
            "end": {"dateTime": end_time, "timeZone": "UTC"},
        }

        try:
            created = self.service.events().insert(calendarId="primary", body=event).execute()
            return {"status": "success", "link": created.get("htmlLink")}
        except Exception as exc:
            logger.error("Error creating event: %s", exc)
            return {"error": "Failed to create calendar event."}
