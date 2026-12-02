# Connecting your accounts

Connect only what you want. Chat, research, web search, scraping and
fact-check work without any of these; the mail features need Gmail (section 1). Every section ends with a one-line check.

## 1. Gmail (real mail + replies)

Google does **not** accept your normal password here - it requires a 16-character
**app password**.

1. Go to **myaccount.google.com/apppasswords** (2-Step Verification must be on;
   Google will offer to set it up if it is not).
2. Create a password, name it anything ("daily-agent"), copy it.
3. Open `.env` in the project folder and fill in:

```
GMAIL_ADDRESS=yourgmail@gmail.com
GMAIL_APP_PASSWORD=abcd efgh ijkl mnop     <- paste it here, spaces are fine
```

Check: `agent digest` - it should print a digest built from your real mail and
save it to `daily_agent/data/`.

## 2. Google Calendar (real events)

One-time setup in Google Cloud Console (~5 min), then one browser click per
machine.

**Console setup (once per Google account):**

1. Go to **console.cloud.google.com**, sign in, click **Create Project** (top
   left), name it "daily-agent", create.
2. Menu ☰ -> **APIs & Services** -> **Library** -> search **Google Calendar API**
   -> **Enable**.
3. Menu ☰ -> **APIs & Services** -> **OAuth consent screen** -> **External** ->
   fill only App name + your email twice (user support email too) -> save.
   On the **Test users** step click **+ Add users** and add your own Gmail.
   **Do not skip this step** - if you later see "Access blocked: app has not
   completed verification", this is the missing piece.
4. **APIs & Services** -> **Credentials** -> **+ Create Credentials** -> **OAuth
   client ID** -> Application type: **Desktop app** -> Create.
5. You now see **Your Client ID** and **Your Client Secret**. On the same dialog
   there is a **Download JSON** button - download it.

**In the project:** put that file here (exact filename):

```
daily_agent/data/client_secret.json
```

(replace the whole file - the new one contains your ID and secret inside; the
older name `credentials.json` also works if you already saved it that way).

The **first time** the agent touches your calendar, a browser window opens:

1. Pick your Google account.
2. "Google hasn't verified this app" -> **Continue** (it's your own app).
3. **Allow** the Calendar permission.

The browser click is never needed again - the access token is cached to
`data/calendar_token.json`.

Check: `agent chat`, then ask it to list your next events.

## 3. Telegram (approvals on your phone)

1. In Telegram, search **@BotFather** -> send `/newbot` -> choose a name, then a
   username ending in `bot` (e.g. `my_daily_bot`).
2. BotFather replies with a **token** like `7684...:AAF...` -> copy it.
3. Open a chat with **your new bot** and press **START**. Without this the bot
   cannot message you and you get a 403 error later.
4. Search **@userinfobot** -> send it any message -> it replies with your
   **Id** (a number like `1234567890`) -> that is your chat id.

Fill in `.env`:

```
TELEGRAM_BOT_TOKEN=7684...:AAF...
TELEGRAM_CHAT_ID=1234567890
```

Check: `agent telegram` - it validates the token, finds the chat and confirms
the connection (it also refuses if you accidentally paste the bot's own id as
the chat id).

**Chatting with it:** once the daemon runs (`agent daemon start`), the bot is
your agent's chat. Send it any message - "what's in my mail", "remember that
I hate mornings", "research used car prices" - it answers with all its tools,
and sensitive actions (creating calendar events) arrive as Allow/Deny buttons.
Every message starts fresh - no conversation history is kept between messages.
Only your chat id is answered; anyone else who finds the bot gets silence.

## 4. OpenRouter (optional cloud model)

The agent runs on local models by default. If you also want a cloud option:

1. Go to **openrouter.ai** -> sign in -> **Keys** -> **Create Key** -> copy it.
2. In `.env`:

```
OPENROUTER_API_KEY=sk-or-...
PROVIDER=cloud
```

3. In `daily_agent/agent/core.py` find `CLOUD_MODEL` and set it to any model id
   from openrouter.ai/models (default `openrouter/free`).

`PROVIDER=local` switches back to your own machine. `agent chat` also asks
interactively at startup.

## .env reference

```
GMAIL_ADDRESS=yourgmail@gmail.com     # section 1
GMAIL_APP_PASSWORD=                   # section 1
TELEGRAM_BOT_TOKEN=                   # section 3
TELEGRAM_CHAT_ID=                     # section 3
OPENROUTER_API_KEY=                   # section 4 (optional)
PROVIDER=local                        # local | cloud
API_KEY=ollama                        # fixed value, Ollama ignores real keys
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| "Access blocked: ... not completed verification" | OAuth consent screen -> Test users -> add your own Gmail |
| Gmail login failed / invalid credentials | It must be an **app password**, not your normal password |
| Telegram 403 / chat not found | Press **START** in your bot's chat; re-check the chat id |
| 401 in Telegram | Token from @BotFather is incomplete or wrong |
| "no module named requests" (or any module) | Activate the venv / use the venv python: `.venv\Scripts\python` |
| Context length error in chat | Free up memory or use a shorter page; the models have a 16k window |
| Nothing happens at 08:00 | Is the daemon running? `agent daemon status` |
