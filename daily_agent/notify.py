"""Telegram notifications and remote approvals.

Each user connects their own chat:  python -m daily_agent telegram
It asks for the bot token (from @BotFather) and chat id (from @userinfobot),
saves them into .env and sends a test message.
"""
import os
import sys
import threading
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()  # work standalone, no matter who imports us

try:  # emoji in the console fallback shouldn't crash on Windows
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"

PENDING = {}            # message_id -> {"event": Event, "result": 'pos'/'neg'/False/None}
MESSAGE_HANDLER = None  # set by the bot: fn(message) - runs in its own thread
POLLER = None           # the running update-reader thread (start_poller)
_offset = 0             # telegram cursor: every update we read is confirmed, never resent


def configured():
    return bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))


def _api(method, payload):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    r = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                      json=payload, timeout=30)
    r.raise_for_status()
    return r.json()


def _save_to_env(key, value):
    """Write key=value into .env, replacing the line if it already exists."""
    lines = ENV_PATH.read_text().splitlines()
    out, found = [], False
    for line in lines:
        if line.startswith(key + "="):
            line, found = f"{key}={value}", True
        out.append(line)
    if not found:
        out.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(out) + "\n", encoding="utf-8")


def setup():
    """The user pastes their own token and chat id; we save and test it."""
    token = input("Paste your Telegram bot token (from @BotFather): ").strip()
    chat_id = input("Paste your chat id (from @userinfobot): ").strip()
    if not token or not chat_id:
        print("Both values are needed - nothing saved.")
        return
    if ":" in token and token.split(":")[0] == chat_id:
        print(f"STOP: {chat_id} is the BOT's id, not yours - it's the number before the ':'")
        print("in the token. Get your own id from @userinfobot and run this again.")
        return
    _save_to_env("TELEGRAM_BOT_TOKEN", token)
    _save_to_env("TELEGRAM_CHAT_ID", chat_id)
    os.environ["TELEGRAM_BOT_TOKEN"] = token  # use immediately, no restart needed
    os.environ["TELEGRAM_CHAT_ID"] = chat_id
    try:
        me = _api("getMe", {})
        username = me["result"]["username"]
        send("✅ daily-agent connected. Approvals will arrive here.")
        print(f"Connected to @{username} - check Telegram for the test message.")
    except Exception as e:
        print(f"Saved, but the test message failed: {e}")
        print(f"Most common cause: open Telegram, find your bot, press START.")
        print("Then run this command again.")


def send(text, markdown=False):
    """One-way notification. Never raises: a dead telegram must not kill jobs."""
    if not configured():
        print(f"(telegram not configured) {text[:120]}")
        return
    payload = {"chat_id": os.getenv("TELEGRAM_CHAT_ID"), "text": text[:4000]}
    if markdown:
        payload["parse_mode"] = "Markdown"
    try:
        _api("sendMessage", payload)
    except Exception as e:
        if not markdown:
            print(f"(telegram send failed: {str(e)[:80]}) - message was: {text[:80]}")
            return
        try:  # model output often breaks telegram's markdown - send it plain
            payload.pop("parse_mode")
            _api("sendMessage", payload)
        except Exception as e2:
            print(f"(telegram send failed: {str(e2)[:80]}) - message was: {text[:80]}")


def ask(text, timeout_minutes=30, buttons=("Send positive", "Send negative", "Skip")):
    """Send text with buttons and wait. Returns 'pos', 'neg', False (skip) or
    None (timeout / telegram broken). The daemon's poller resolves the wait;
    without it (manual runs) we poll inline."""
    if not configured():
        return None
    try:
        message = _api("sendMessage", {
            "chat_id": os.getenv("TELEGRAM_CHAT_ID"), "text": text[:4000],
            "reply_markup": {"inline_keyboard": [[
                {"text": buttons[0], "callback_data": "pos"},
                {"text": buttons[1], "callback_data": "neg"},
                {"text": buttons[2], "callback_data": "skip"}]]}})
    except Exception as e:
        print(f"(telegram ask failed: {str(e)[:80]}) - treating as unanswered")
        return None

    entry = {"event": threading.Event(), "result": None}
    mid = message["result"]["message_id"]
    PENDING[mid] = entry
    if POLLER and POLLER.is_alive():
        entry["event"].wait(timeout_minutes * 60)  # the poller calls _dispatch
    else:
        _wait_inline(entry, timeout_minutes)  # manual run: read updates ourselves
    PENDING.pop(mid, None)
    return entry["result"]


def _wait_inline(entry, timeout_minutes):
    deadline = time.time() + timeout_minutes * 60
    while time.time() < deadline and not entry["event"].is_set():
        try:
            updates = _api("getUpdates", {"timeout": 25, "offset": _offset})
        except Exception:
            time.sleep(3)
            continue
        for update in updates["result"]:
            _dispatch(update)
        if entry["event"].is_set():
            break


def _dispatch(update):
    """Route one telegram update: button taps resolve pending asks,
    text messages go to the bot's chat handler (its own thread)."""
    global _offset
    _offset = update["update_id"] + 1  # confirmed - telegram never sends it again
    try:
        query = update.get("callback_query")
        if query:
            try:
                _api("answerCallbackQuery", {"callback_query_id": query["id"]})
            except Exception:
                pass  # already answered once - fine
            # message can be missing for very old button messages (Bot API 7+)
            message_id = (query.get("message") or {}).get("message_id")
            entry = PENDING.get(message_id)
            if entry is not None:
                entry["result"] = query["data"] if query["data"] in ("pos", "neg") else False
                entry["event"].set()
            elif (query.get("data") or "") in ("pos", "neg", "skip"):
                # a button on a question whose run died (e.g. the daemon was
                # restarted mid-ask) - the tap must not vanish silently
                send("⌛ That request expired - the agent was restarted. It will "
                     "ask again if the mail still needs an answer.")
            return
        message = update.get("message") or update.get("edited_message")
        if message and MESSAGE_HANDLER:
            threading.Thread(target=MESSAGE_HANDLER, args=(message,), daemon=True).start()
    except Exception as e:
        print(f"(poller: skipping a malformed update: {str(e)[:100]})")
        from .log import log
        log("poller:", "malformed update skipped:", str(e)[:100])


def start_poller():
    """Start the background update reader. Call once when the daemon starts;
    buttons and telegram chat only work while it is running."""
    global POLLER
    if not configured() or (POLLER and POLLER.is_alive()):
        return False
    POLLER = threading.Thread(target=_poll_loop, daemon=True)
    POLLER.start()
    return True


def _poll_loop():
    cycle = 0
    while True:
        cycle += 1
        try:
            # no allowed_updates here ON PURPOSE: mixing getUpdates calls with
            # different parameter sets makes telegram answer 409 conflicts
            updates = _api("getUpdates", {"timeout": 25, "offset": _offset})
        except Exception as e:
            print(f"(poller cycle {cycle}: FAILED {type(e).__name__}: {str(e)[:90]})")
            if "409" in str(e):  # another getUpdates poller is stealing updates
                print("(poller: 409 conflict - waiting for the other session to expire)")
                from .log import log
                log("poller:", "409 conflict - another poller is active")
                time.sleep(10)  # a killed long-poll lingers server-side: give it time to die
                continue
            time.sleep(3)  # telegram hiccup or nothing configured - keep breathing
            continue
        if cycle <= 3 or updates["result"]:
            print(f"(poller cycle {cycle}: ok, {len(updates['result'])} updates)")
        for update in updates["result"]:
            try:
                _dispatch(update)  # one bad update must never kill the poller
            except Exception as e:
                print(f"(poller: skipping a bad update: {str(e)[:100]})")
                time.sleep(0.1)
