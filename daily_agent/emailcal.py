"""Email-to-calendar routing: appointments found in new mail become calendar
events - always behind an approval (terminal, or a tap on Telegram)."""
import json
from datetime import datetime

from . import config, notify
from .calendar import manager as calendar
from .email import fetcher
from .memory.store import Store
from .webscrape import chat as ollama_chat

EXTRACT_PROMPT = """You detect calendar appointments in emails. If the email contains a
meeting, appointment, dinner invitation or deadline with a date/time, extract it as JSON:
{"event": {"title": "...", "start": "YYYY-MM-DDTHH:MM:SS", "duration_min": 60,
           "location": "", "notes": "..."}}
Rules: resolve relative days ("Thursday") to real dates based on the email's sent date;
if only a date is given, use 09:00 and mention it in notes. If there is NO appointment,
respond with exactly: {"event": null}
Respond with JSON only."""


def extract_appointment(mail):
    raw = ollama_chat(
        f"Email sent {mail.received_at}\nFrom: {mail.from_addr}\n"
        f"Subject: {mail.subject}\n\n{mail.body[:1500]}",
        EXTRACT_PROMPT, json_mode=True, max_tokens=300)
    try:
        event = json.loads(raw).get("event")
        if event and event.get("title") and event.get("start"):
            return event
    except (json.JSONDecodeError, AttributeError):
        pass
    return None


def conflicts(event, upcoming_events):
    """Same-day clash check against what's already in the calendar."""
    # emails carry local wall times (naive), Google returns aware ones - compare both naive
    start = datetime.fromisoformat(event["start"]).replace(tzinfo=None)
    hits = []
    for e in upcoming_events:
        try:
            other = datetime.fromisoformat(e["start"]).replace(tzinfo=None)
        except (ValueError, KeyError):
            continue
        if start.date() == other.date() and abs((start - other).total_seconds()) < 7200:
            hits.append(e["title"])
    return hits


def route_mail(mail, store, headless):
    """One mail -> maybe one calendar event. Returns a short status string."""
    event = extract_appointment(mail)
    if not event:
        store.mark("routed", mail.uid)
        return None

    clashes = conflicts(event, calendar.upcoming(20))
    question = (f"📅 Appointment from email '{mail.subject}':\n"
                f"{event['title']} at {event['start']}")
    if clashes:
        question += f"\n⚠️ possible conflict with: {', '.join(clashes)}"
    question += "\n\nCreate this calendar event?"

    if headless:  # daemon: ask on Telegram
        approved = notify.ask(question)
        if approved is None:
            notify.send(f"⌛ Nobody approved '{event['title']}' - not created.")
    else:        # terminal
        print(question)
        approved = input("    Create? [y/N]: ").strip().lower() == "y"

    if approved:
        ref = calendar.create_event(title=event["title"], start=event["start"],
                                    duration_min=int(event.get("duration_min", 60)),
                                    location=event.get("location", ""),
                                    notes=event.get("notes", ""))
        store.add_event_note(event["title"],
                              f"Scheduled event '{event['title']}' at {event['start']}. "
                              f"From email '{mail.subject}'. {event.get('notes', '')}")
        notify.send(f"✅ Calendar: {event['title']} at {event['start']}")
        status = f"created {ref}"
    else:
        status = "not approved"
    store.mark("routed", mail.uid)
    from .log import log
    log("calendar_router:", event["title"], event["start"], "->", status)
    return status


def run_router(headless=False):
    """Check all new mail for appointments. Idempotent via routed marks."""
    if not config.email_configured():
        return "gmail not configured - see SETUP.md section 1"
    store = Store()
    mails = fetcher.fetch_unread()
    created, skipped = 0, 0
    for mail in mails:
        if store.exists("routed", mail.uid):
            continue  # handled in an earlier run
        status = route_mail(mail, store, headless)
        if status:
            created += 1
        else:
            skipped += 1
    return f"{len(mails)} mail: {created} appointments routed, {skipped} without event"


if __name__ == "__main__":
    print(run_router())
