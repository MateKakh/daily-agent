"""Jobs the engine runs: incremental mail sync and the daily briefing."""
from datetime import datetime, timedelta

from . import config
from .calendar import manager as calendar
from .email import fetcher
from .memory.store import Store


def email_monitor(engine):
    if not config.email_configured():
        return "gmail not configured - see SETUP.md section 1"
    # the uid check makes this idempotent - no mail is ever stored twice
    mails = fetcher.fetch_unread()
    store = Store()
    new = [m for m in mails if not store.exists("mail", m.uid)]
    for mail in new:
        store.add_mail(mail)
    return f"{len(mails)} fetched, {len(new)} new"


def daily_briefing(engine):
    store = Store()
    today = datetime.now().strftime("%Y-%m-%d")

    events = calendar.upcoming(5)
    due = store.due_reminders()
    upcoming = store.upcoming_reminders(5)
    since = (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds")
    fresh = store.db.execute(
        "SELECT title FROM documents WHERE kind='mail' AND created_at > ? "
        "ORDER BY created_at DESC LIMIT 10", (since,)).fetchall()

    lines = [f"# Daily briefing {today}", "", "## Next events"]
    lines += [f"- {e['start'][:16]}: {e['title']}" for e in events] or ["- (none)"]
    lines += ["", "## Reminders"]
    lines += [f"- DUE: {t} (was {d})" for _id, t, _n, d in due]
    lines += [f"- {d[:16]}: {t}" for _id, t, _n, d in upcoming] or ["- (none scheduled)"]
    lines += ["", "## New mail (last 24h)"]
    lines += [f"- {title}" for (title,) in fresh] or ["- (no new mail)"]

    path = config.DATA_DIR / f"briefing_{today}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    engine.log("scheduler", "daily_briefing", f"written {path.name}")
    return (f"briefing written to {path.name} ({len(events)} events, "
            f"{len(due)} due reminders, {len(fresh)} fresh mails)")


def autoreply_monitor(engine):
    """Scheduled autonomous version: drafts replies and asks on Telegram."""
    from .autoreply import run_autoreply
    return run_autoreply(headless=True)


def calendar_router(engine):
    """Scheduled autonomous version: mail appointments -> calendar, via Telegram."""
    from .emailcal import run_router
    return run_router(headless=True)
