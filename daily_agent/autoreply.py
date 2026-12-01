"""Email auto-responder: read new mail, summarize it, check the calendar for
the date it mentions, draft two replies, and ask before sending - in the
terminal or on Telegram."""
import json
import os
import subprocess
import time
import re

import requests

from . import config, notify
from .email import fetcher
from .memory.store import Store

OLLAMA = "http://localhost:11434"
MODEL = "qwen3.5:9b"  # any name from `ollama list`

WRITER_PROMPT = """You are an expert at answering emails. Based on the email and the known
information, write TWO versions of a reply: a positive one (accepting, confirming, agreeing)
and a negative one (politely declining). Each version must be professional and under 100
words. Use only what the known information says - do not invent facts.
If a calendar status is provided, respect it: when the user is FREE, the positive version
accepts the proposed time; when the user is BUSY, the positive version must offer a
different time instead of accepting the clashing one.
End with the last sentence - NO sign-off like "Best regards", "Kind regards", "Sincerely"
or a name. Respond with JSON only: {"positive": "...", "negative": "..."}"""

SIGN_OFF = re.compile(  # stripped even if the model adds one despite the prompt
    r"\s*(?:best regards|kind regards|warm regards|regards|sincerely|"
    r"yours sincerely|yours truly|respectfully|best)[,.!]?\s*(?:\n.*)*$", re.I)


def strip_sign_off(text):
    return SIGN_OFF.sub("", text).rstrip()


def chat(system, user):
    r = requests.post(f"{OLLAMA}/api/chat", json={
        "model": MODEL, "stream": False, "think": False,
        "options": {"num_ctx": 16_384, "temperature": 0.2, "num_predict": 500},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}]}, timeout=300)
    r.raise_for_status()
    return r.json()["message"]["content"]


def analyze_mail(mail):
    """One LLM look at a new mail: a short summary + does it need a reply."""
    raw = chat("You analyze emails. Reply with JSON only.",
               f"From: {mail.from_addr}\nSubject: {mail.subject}\n\n{mail.body[:1500]}\n\n"
               "Summarize this email in 1-2 short sentences and decide if it needs a reply "
               "(a question, an invitation, or a request counts; newsletters do not). "
               'JSON only: {"summary": "...", "needs_reply": true}')
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, flags=re.S)
        try:
            data = json.loads(match.group(0))
        except (AttributeError, json.JSONDecodeError):
            return "", True  # analysis failed: treat it as needing a reply
    return data.get("summary", ""), bool(data.get("needs_reply"))


def availability_line(mail):
    """Free or busy at the date this mail talks about, from the real calendar."""
    from .calendar import manager as calendar
    from .emailcal import conflicts, extract_appointment
    event = extract_appointment(mail)
    if not event:
        return ""  # no date or time mentioned in this mail
    clashes = conflicts(event, calendar.upcoming(30))
    if clashes:
        return f"📅 Calendar at {event['start']}: BUSY - clashes with: {', '.join(clashes)}"
    return f"📅 Calendar at {event['start']}: you are FREE"


def draft_reply(mail, store, calendar_info=""):
    """Two drafts grounded in the knowledge base and the user's calendar status."""
    knowledge = store.search(f"{mail.subject} {mail.body[:300]}", k=5)
    context = "\n\n".join(f"- {h['title']}: {h['content'][:300]}" for h in knowledge) or "(none)"
    if calendar_info:
        context += f"\n\nCalendar status: {calendar_info}"
    raw = chat(WRITER_PROMPT,
               f"Email to answer:\nFrom: {mail.from_addr}\nSubject: {mail.subject}\n\n"
               f"{mail.body[:2000]}\n\nKnown information:\n{context}")
    try:
        versions = json.loads(raw)
        positive = versions.get("positive") or raw
        negative = versions.get("negative") or "(no negative version)"
    except json.JSONDecodeError:
        positive, negative = raw, "(no negative version)"
    return strip_sign_off(positive).strip(), strip_sign_off(negative).strip()


def _lock_held_by_live_process(lock):
    """True if the process that wrote the lock still exists. A run killed by a
    daemon restart leaves its lock behind - that orphan must not block runs."""
    try:
        pid = int(lock.read_text().strip())
    except (ValueError, OSError):
        return True  # unreadable: assume held, the age check is the fallback
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"],
                             capture_output=True, timeout=10).stdout.decode()
    except Exception:
        return True  # tasklist unavailable (non-windows): assume held
    return str(pid) in out


def run_autoreply(headless=False):
    """The whole flow over unread mail. Sends only after approval - which in
    headless mode (daemon) arrives as a tap on Telegram."""
    lock = config.DATA_DIR / "autoreply.lock"
    if (lock.exists() and (time.time() - lock.stat().st_mtime) < 2400  # 40 min
            and _lock_held_by_live_process(lock)):
        return "another autoreply run is already active"  # one poller, ever
    lock.write_text(str(os.getpid()))

    store = Store()
    mails = (fetcher.fetch_simulated() if not config.email_configured()
             else fetcher.fetch_unread())
    drafted, sent, skipped = 0, 0, 0

    try:
        for mail in mails:
            if store.exists("replied", mail.uid):  # handled in an earlier run
                continue
            summary, needs_reply = analyze_mail(mail)
            if not needs_reply:
                notify.send(f"📬 {mail.subject}\n📝 {summary or '(no summary)'} - no reply needed.")
                store.add_mail(mail)  # remember its content
                store.mark("replied", mail.uid)
                skipped += 1
                continue
            cal_line = availability_line(mail)
            positive, negative = draft_reply(mail, store, calendar_info=cal_line)
            question = (f"📬 New mail: {mail.subject}\nFrom: {mail.from_addr}\n\n"
                        f"📝 Summary: {summary or mail.subject}\n"
                        f"{cal_line}\n\n"
                        f"👍 POSITIVE VERSION:\n{positive}\n\n"
                        f"👎 NEGATIVE VERSION:\n{negative}")
            drafted += 1
            if not config.email_configured():
                print(f"--- {mail.subject}\n    (gmail not configured - draft only)\n"
                      f"    POSITIVE: {positive}\n    NEGATIVE: {negative}\n")
                store.mark("replied", mail.uid)
                continue
            decision = False  # did the user actually answer?
            if headless:  # daemon: ask on Telegram, give up after the timeout
                choice = notify.ask(question)
                if choice is None:
                    notify.send(f"⌛ Nobody answered for '{mail.subject}' - "
                                "will ask again on the next run.")
                else:
                    decision = True
            else:        # terminal
                print(question)
                answer = input("    Send positive (p), negative (n) or skip (Enter)? ").strip().lower()
                choice = "pos" if answer == "p" else ("neg" if answer == "n" else False)
                decision = True
            if choice:
                draft = positive if choice == "pos" else negative
                fetcher.send_mail(mail.from_addr, f"Re: {mail.subject}", draft)
                sent += 1
                from .log import log
                log("autoreply sent:", f"Re: {mail.subject} -> {mail.from_addr}",
                    "(negative version)" if choice == "neg" else "(positive version)")
                notify.send(f"✅ Reply sent to {mail.from_addr}: Re: {mail.subject}")
            store.add_mail(mail)          # remember content
            if decision:  # only a decided mail is done - unanswered ones re-ask next run
                store.mark("replied", mail.uid)

        return f"{len(mails)} mail: {drafted} drafted, {sent} sent, {skipped} skipped"
    finally:
        lock.unlink()  # release the lock no matter how the run ends


if __name__ == "__main__":
    print(run_autoreply())
