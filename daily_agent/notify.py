"""Telegram notifications and remote approvals.

Each user connects their own chat:  python -m daily_agent telegram
It asks for the bot token (from @BotFather) and chat id (from @userinfobot),
saves them into .env and sends a test message.
"""
import os
import sys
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


def send(text):
    """One-way notification. Never raises: a dead telegram must not kill jobs."""
    if not configured():
        print(f"(telegram not configured) {text[:120]}")
        return
    try:
        _api("sendMessage", {"chat_id": os.getenv("TELEGRAM_CHAT_ID"), "text": text[:4000]})
    except Exception as e:
        print(f"(telegram send failed: {str(e)[:80]}) - message was: {text[:80]}")


def ask(text, timeout_minutes=30):
    """Send text with Send-positive / Send-negative / Skip buttons and wait.
    Returns 'pos', 'neg', False (skip) or None (timeout / telegram broken)."""
    if not configured():
        return None
    try:
        message = _api("sendMessage", {
            "chat_id": os.getenv("TELEGRAM_CHAT_ID"), "text": text[:4000],
            "reply_markup": {"inline_keyboard": [[
                {"text": "Send positive", "callback_data": "pos"},
                {"text": "Send negative", "callback_data": "neg"},
                {"text": "Skip", "callback_data": "skip"}]]}})
    except Exception as e:
        print(f"(telegram ask failed: {str(e)[:80]}) - treating as unanswered")
        return None

    deadline = time.time() + timeout_minutes * 60
    offset = 0  # each update we read is confirmed to Telegram, so it never comes back
    while time.time() < deadline:
        try:
            updates = _api("getUpdates", {"timeout": 25, "offset": offset,
                                          "allowed_updates": ["callback_query"]})
        except Exception:
            time.sleep(3)
            continue
        for update in updates["result"]:
            offset = update["update_id"] + 1
            query = update.get("callback_query")
            if not query:
                continue
            try:  # a button from an already-dead question: stop its spinner, move on
                _api("answerCallbackQuery", {"callback_query_id": query["id"]})
            except Exception:
                pass
            if query["message"]["message_id"] == message["result"]["message_id"]:
                return query["data"] if query["data"] in ("pos", "neg") else False
    return None
