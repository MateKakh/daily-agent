"""Telegram chat: talk to the main agent from your phone, all tools included.

Starts together with the daemon (python -m daily_agent daemon start) and only
ever answers the chat id configured in .env - strangers who find the bot get
no response, so your mail and calendar stay yours.
"""
import os
import threading

from . import notify
from .agent import core

_turn_lock = threading.Lock()  # one answer at a time, no interleaved replies
_agent = None

WELCOME = (
    "👋 I'm your daily agent - everything works here in chat:\n"
    "email, calendar, memory, reminders, web search, scraping,\n"
    "deep research and fact-checking. Just ask - every message\n"
    "starts fresh. Sensitive actions (like creating calendar\n"
    "events) will ask for your approval with buttons."
)


def _agent_or_local():
    global _agent
    if _agent is None:
        try:
            _agent = core.Agent()  # provider from .env: local or cloud
        except RuntimeError as e:
            notify.send(f"(cloud model unavailable: {e}) staying local")
            _agent = core.Agent(provider="local")
        core.approve_hook = _approve  # input() would hang forever in a thread
    return _agent


def _approve(question):
    """A sensitive tool action asked from telegram: approval by buttons."""
    answer = notify.ask(f"⚠️ The agent wants to run:\n{question}\n\nAllow it?",
                        timeout_minutes=10, buttons=("✅ Allow", "❌ Deny", "Skip"))
    return answer == "pos"


def _chunks(text):
    """Telegram caps messages at 4096 chars - split at newline boundaries."""
    while len(text) > 4000:
        cut = text.rfind("\n", 0, 4000)
        cut = cut if cut > 1000 else 4000
        yield text[:cut]
        text = text[cut:].lstrip()
    if text:
        yield text


def handle_message(message):
    from .log import log
    chat_id = str(message["chat"]["id"])
    text = (message.get("text") or "").strip() or "(no text: voice/photo/sticker)"
    if chat_id != (os.getenv("TELEGRAM_CHAT_ID") or ""):
        log("bot message:", text[:80], f"- IGNORED, chat {chat_id} is not the owner")
        return  # not your chat - never let anyone else reach your accounts
    log("bot message:", text[:120])
    if not message.get("text") or not text:
        notify.send("I can only read text messages here - please type it out.")
        return
    if text.startswith("/start"):
        notify.send(WELCOME)
        return
    try:
        notify._api("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except Exception:
        pass  # cosmetic only
    try:
        agent = _agent_or_local()
        with _turn_lock:  # answer one message at a time; each message is a
            reply, _ = agent.chat([{"role": "user", "content": text}])  # fresh start
        for chunk in _chunks(reply or "(no answer)"):
            notify.send(chunk, markdown=True)
    except Exception as e:
        notify.send(f"⚠️ error while answering: {str(e)[:200]}")


def start():
    """Called by the daemon: register the chat handler and start the poller."""
    notify.MESSAGE_HANDLER = handle_message
    if notify.start_poller():
        print("telegram bot: listening for messages")
        from .log import log
        log("bot:", "telegram poller started")
    elif not notify.configured():
        print("(telegram not configured - chat disabled, jobs still ask in terminal)")
    else:
        print("(telegram poller already running - chat works, this start changed nothing)")
