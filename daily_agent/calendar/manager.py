"""Google Calendar with OAuth, or a local JSON file when Google isn't set up."""
import json
from datetime import datetime, timedelta, timezone

from .. import config

FALLBACK = config.DATA_DIR / "calendar_fallback.json"
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def _client_secret_path():
    """Google's quickstart calls it credentials.json; we accept both names."""
    for name in ("client_secret.json", "credentials.json"):
        path = config.DATA_DIR / name
        if path.exists():
            return path
    return None


def _google_ready():
    return _client_secret_path() is not None


def _service():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    token_path = config.DATA_DIR / "calendar_token.json"
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(_client_secret_path()), SCOPES)
            creds = flow.run_local_server(port=0)  # browser asks once, token is cached
        token_path.write_text(creds.to_json())  # save for the next run
    return build("calendar", "v3", credentials=creds)


def create_event(title, start, duration_min=60, location="", notes=""):
    start_dt = datetime.fromisoformat(start)
    if start_dt.tzinfo is None:
        start_dt = start_dt.astimezone()
    body = {"summary": title,
            "start": {"dateTime": start_dt.isoformat()},
            "end": {"dateTime": (start_dt + timedelta(minutes=duration_min)).isoformat()}}
    if location:
        body["location"] = location
    if notes:
        body["description"] = notes

    if _google_ready():
        from googleapiclient.errors import HttpError
        try:
            event = _service().events().insert(calendarId="primary", body=body).execute()
            return f"google:{event['id']}"
        except HttpError as error:
            print(f"Google Calendar error: {error}")
            raise  # the approval-gate tool path reports it to the model

    events = json.loads(FALLBACK.read_text()) if FALLBACK.exists() else []
    ref = f"local:{len(events) + 1}"
    events.append({"id": ref, **body})
    FALLBACK.write_text(json.dumps(events, indent=2))
    return ref


def upcoming(n=10):
    now = datetime.now(timezone.utc)
    if _google_ready():
        from googleapiclient.errors import HttpError
        try:
            service = _service()
            result = service.events().list(
                calendarId="primary",
                timeMin=now.isoformat(),
                maxResults=n,
                singleEvents=True,
                orderBy="startTime",
            ).execute()
            events = result.get("items", [])
            return [{"id": e["id"], "title": e.get("summary", "(no title)"),
                     "start": e["start"].get("dateTime", e["start"].get("date")),
                     "location": e.get("location", "")} for e in events]
        except HttpError as error:
            print(f"Google Calendar error: {error}")
            return []

    events = json.loads(FALLBACK.read_text()) if FALLBACK.exists() else []
    parsed = [{"id": e["id"], "title": e.get("summary", "(no title)"),
               "start": e["start"]["dateTime"],
               "location": e.get("location", "")}
              for e in events
              if datetime.fromisoformat(e["start"]["dateTime"]) >= now]
    return sorted(parsed, key=lambda x: x["start"])[:n]
