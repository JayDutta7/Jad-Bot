import os
import logging
from datetime import datetime
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ['https://www.googleapis.com/auth/calendar']

class CalendarService:
    def __init__(self, token_file="token.json", creds_file="credentials.json"):
        self.creds = None
        
        if os.path.exists(token_file):
            self.creds = Credentials.from_authorized_user_file(token_file, SCOPES)
            
        if not self.creds or not self.creds.valid:
            if self.creds and self.creds.expired and self.creds.refresh_token:
                try:
                    self.creds.refresh(Request())
                except Exception as e:
                    logging.warning(f"Failed to refresh token: {e}")
                    self.creds = None
            
            if not self.creds:
                if not os.path.exists(creds_file):
                    logging.warning(f"Google Calendar credentials not found at {creds_file}. Please download the OAuth client secret from Google Cloud Console.")
                else:
                    try:
                        flow = InstalledAppFlow.from_client_secrets_file(creds_file, SCOPES)
                        self.creds = flow.run_local_server(port=0)
                        with open(token_file, 'w') as token:
                            token.write(self.creds.to_json())
                    except Exception as e:
                        logging.error(f"Failed to initialize Google Calendar OAuth: {e}")

        if self.creds:
            self.service = build('calendar', 'v3', credentials=self.creds)
        else:
            self.service = None

    def list_upcoming_events(self, max_results: int = 5) -> list[dict]:
        if not self.service:
            return [{"error": "Google Calendar not configured."}]
            
        try:
            now = datetime.utcnow().isoformat() + 'Z'
            events_result = self.service.events().list(
                calendarId='primary', timeMin=now,
                maxResults=max_results, singleEvents=True,
                orderBy='startTime').execute()
            events = events_result.get('items', [])
            
            result = []
            for event in events:
                start = event['start'].get('dateTime', event['start'].get('date'))
                result.append({
                    "summary": event.get("summary", "No Title"),
                    "start": start,
                    "description": event.get("description", "")
                })
            return result
        except Exception as e:
            logging.error(f"Error fetching calendar events: {e}")
            return [{"error": f"Failed to fetch events: {e}"}]

    def create_event(self, summary: str, start_time: str, end_time: str, description: str = "") -> dict:
        if not self.service:
            return {"error": "Google Calendar not configured."}
            
        event = {
            'summary': summary,
            'description': description,
            'start': {'dateTime': start_time, 'timeZone': 'UTC'},
            'end': {'dateTime': end_time, 'timeZone': 'UTC'},
        }
        
        try:
            event = self.service.events().insert(calendarId='primary', body=event).execute()
            return {"status": "success", "link": event.get('htmlLink')}
        except Exception as e:
            logging.error(f"Error creating event: {e}")
            return {"error": f"Failed to create event: {e}"}
