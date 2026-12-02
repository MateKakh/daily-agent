"""Morning routine: fetch mail, classify, propose events, pause for approval, digest."""
import json
import re
from datetime import datetime

import requests
from typing_extensions import TypedDict
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from .. import config
from ..calendar import manager as calendar
from ..email import fetcher
from ..memory.store import Store

store = Store()
THINK = re.compile(r"<think.*?</think\s*>", flags=re.S)  # some models leak their reasoning


def chat(prompt):
    r = requests.post("http://localhost:11434/api/chat", json={
        "model": "qwen3.5:9b",  # any name from `ollama list`
        "stream": False, "think": False,
        "options": {"num_ctx": 16_384, "temperature": 0, "num_predict": 800},
        "messages": [{"role": "user", "content": prompt}],
    }, timeout=600)
    r.raise_for_status()
    return r.json()["message"]["content"]


def ask_llm(prompt):
    """Chat + pull the JSON out of whatever the model wrapped it in."""
    text = THINK.sub("", chat(prompt)).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"[\[{].*[\]}]", text, flags=re.S)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
    return None


class MorningState(TypedDict):
    mails: list[dict]
    classified: list[dict]
    proposed_events: list[dict]
    approved_events: list[dict]
    created: list[str]
    digest: str


def fetch_mail(state):
    if not config.email_configured():
        print("gmail not configured - see SETUP.md section 1")
        return {"mails": []}
    mails = fetcher.fetch_unread()
    for mail in mails:
        store.add_mail(mail)
    return {"mails": [{"uid": m.uid, "from": m.from_addr, "subject": m.subject,
                       "date": m.received_at, "body": m.body[:1500]} for m in mails]}


def classify(state):
    if not state["mails"]:
        return {"classified": []}
    listing = "\n\n".join(
        f"[{m['uid']}] From: {m['from']} | Subject: {m['subject']}\n{m['body'][:600]}"
        for m in state["mails"])
    raw = ask_llm(
        "Classify each email into exactly one category:\n"
        '- "event": contains or asks about a meeting/appointment/deadline with a date or time\n'
        '- "action": needs a task from the user (reply, pay, decide, buy) but no calendar date\n'
        '- "fyi": informational only\n\n'
        f'Emails:\n{listing}\n\n'
        'Return an item for EVERY uid listed - never skip one.\n'
        'Reply with JSON only: {"items": [{"uid": "...", "category": "event|action|fyi", "reason": "one short sentence"}]}'
    )
    items = (raw or {}).get("items", [])
    return {"classified": items if isinstance(items, list) else []}


def extract_events(state):
    event_mails = [m for m in state["mails"]
                   if any(c["uid"] == m["uid"] and c["category"] == "event"
                          for c in state["classified"])]
    if not event_mails:
        return {"proposed_events": []}
    today = datetime.now().strftime("%A %Y-%m-%d")
    listing = "\n\n".join(
        f"[uid={m['uid']}] From: {m['from']} | Date-sent: {m['date']} | {m['subject']}\n{m['body'][:1500]}"
        for m in event_mails)
    raw = ask_llm(
        f'Today is {today}. From these emails, extract every calendar-worthy appointment '
        '(meetings, dinners, reminders about appointments).\n'
        'Rules: resolve relative days ("Thursday", "tomorrow") into real dates in ISO 8601 '
        'format "YYYY-MM-DDTHH:MM:SS"; if an email only names a date without a time, use 09:00 '
        'and say so in the notes; include the source uid of each event.\n'
        f'Emails:\n{listing}\n\n'
        'Reply with JSON only: {"events": [{"source_uid": "...", "title": "...", '
        '"start": "YYYY-MM-DDTHH:MM:SS", "duration_min": 60, "location": "", "notes": "..."}]}'
    )
    events = (raw or {}).get("events", [])
    if not isinstance(events, list):
        return {"proposed_events": []}
    return {"proposed_events": [e for e in events
                                if isinstance(e, dict) and e.get("title") and e.get("start")]}


def approval(state):
    """Does nothing; the graph pauses right before it (interrupt_before)."""
    return {"approved_events": state.get("approved_events", [])}


def create_events(state):
    created = []
    for e in state.get("approved_events", []):
        ref = calendar.create_event(title=e["title"], start=e["start"],
                                    duration_min=int(e.get("duration_min", 60)),
                                    location=e.get("location", ""),
                                    notes=e.get("notes", ""))
        store.add_event_note(e["title"],
                             f"Scheduled event '{e['title']}' at {e['start']}. {e.get('notes', '')}")
        created.append(f"{ref}: {e['title']} at {e['start']}")
    return {"created": created}


def digest(state):
    today = datetime.now().strftime("%Y-%m-%d")
    lines = [f"# Daily digest {today}", ""]
    for cat, heading in [("event", "## Events / appointments"),
                         ("action", "## Needs action"), ("fyi", "## FYI")]:
        rows = [m for m in state["mails"]
                if any(c["uid"] == m["uid"] and c["category"] == cat
                       for c in state["classified"])]
        if rows:
            lines.append(heading)
            lines += [f"- **{m['subject']}** (from {m['from']})" for m in rows]
            lines.append("")
    if state.get("created"):
        lines += ["## Created in your calendar", *[f"- {c}" for c in state["created"]], ""]
    elif state.get("proposed_events"):
        lines += ["## Proposed (not created - awaiting your approval)",
                  *[f"- {e['title']} at {e['start']}" for e in state["proposed_events"]], ""]
    text = "\n".join(lines)
    (config.DATA_DIR / f"digest_{today}.md").write_text(text, encoding="utf-8")
    return {"digest": text}


def build_app(checkpointer=None):
    graph = StateGraph(MorningState)
    for name in (fetch_mail, classify, extract_events, approval, create_events, digest):
        graph.add_node(name.__name__, name)

    graph.add_edge(START, "fetch_mail")
    graph.add_edge("fetch_mail", "classify")
    graph.add_edge("classify", "extract_events")
    graph.add_conditional_edges("extract_events",
                                lambda s: "approval" if s.get("proposed_events") else "digest",
                                {"approval": "approval", "digest": "digest"})
    graph.add_edge("approval", "create_events")
    graph.add_edge("create_events", "digest")
    graph.add_edge("digest", END)

    kwargs = {"interrupt_before": ["approval"]} if checkpointer else {}
    return graph.compile(checkpointer=checkpointer, **kwargs)


def run_morning():
    with SqliteSaver.from_conn_string(str(config.DATA_DIR / "checkpoints.sqlite")) as saver:
        app = build_app(checkpointer=saver)
        cfg = {"configurable": {"thread_id": f"morning-{datetime.now():%Y%m%d%H%M%S}"}}
        state = app.invoke({}, cfg)

        while app.get_state(cfg).next:  # paused at the approval gate
            print("\nProposed calendar events - y(es), n(o) or e(dit):")
            approved = []
            for i, e in enumerate(state.get("proposed_events", []), 1):
                answer = ""
                while answer not in ("y", "n", "e"):
                    answer = input(f"  {i}. {e['title']} @ {e['start']} "
                                    f"({e.get('duration_min', 60)}min) {e.get('location', '')} [y/n/e]: "
                                    ).strip().lower()
                if answer == "e":
                    e["title"] = input("  new title: ") or e["title"]
                    e["start"] = input("  new start (YYYY-MM-DDTHH:MM:SS): ") or e["start"]
                if answer in ("y", "e"):
                    approved.append(e)
            app.update_state(cfg, {"approved_events": approved})
            state = app.invoke(None, cfg)

        print(state["digest"])
        return state["digest"]
