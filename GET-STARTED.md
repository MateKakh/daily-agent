# Get your own Daily Agent (~15 minutes)

This guide takes you from a fresh computer to chatting with **your own private
AI agent** on Telegram. It runs on your PC, on local models - nothing you say or
ask leaves your machine. No accounts needed to start; mail and calendar are an
optional extra at the end.

You need: a PC (Windows, Linux or macOS), ~10 GB of free disk, internet.

## Step 1 - the three foundations

1. **Python 3.11 or newer** - from [python.org/downloads](https://www.python.org/downloads/).
   On Windows, tick **"Add python.exe to PATH"** in the installer - it saves you pain.
2. **Ollama** - from [ollama.com/download](https://ollama.com/download). This is
   the engine that runs the AI models on your machine.
3. **Git** - from [git-scm.com](https://git-scm.com). (No git? Use the green
   **Code -> Download ZIP** button on the repo page instead, and unzip it.)

## Step 2 - the project itself

Open a terminal (Windows: PowerShell) in the folder where you keep projects:

```bash
git clone https://github.com/MateKakh/daily-agent.git
cd daily-agent

# the python environment for this project
python -m venv .venv          # Linux/macOS: python3 -m venv .venv

.venv\Scripts\pip install -r requirements.txt      # Windows
.venv/bin/pip install -r requirements.txt         # Linux/macOS

# the browser used for scraping
.venv\Scripts\playwright install chromium         # Windows
.venv/bin/playwright install chromium             # Linux/macOS

# the AI models (~7 GB, one-time download, free)
ollama pull qwen3.5:9b
ollama pull nomic-embed-text
```

Check it works - this prints the command list:

```bash
.venv\Scripts\python -m daily_agent               # Windows
.venv/bin/python -m daily_agent                   # Linux/macOS
```

## Step 3 - create your Telegram bot (2 minutes)

1. In Telegram, find **@BotFather** -> send `/newbot` -> pick a display name,
   then a username ending in `bot` (like `my_daily_agent_bot`).
2. BotFather shows you a **token** (looks like `1234567:AAxxxxxx...`) - copy it.
   It is the password to your bot: **never post it anywhere**.
3. Open the chat with **your new bot** and press **START**. Skipping this is the
   number one reason for errors later.
4. Find **@userinfobot** -> send it any message -> it replies with your **Id**,
   a plain number like `1234567890`. That is your chat id.

## Step 4 - connect the agent to your bot

```bash
.venv\Scripts\python -m daily_agent telegram      # Windows
.venv/bin/python -m daily_agent telegram          # Linux/macOS
```

It asks for the token and the chat id - paste them. If it says
`Connected to @...`, you will have a test message from your bot in Telegram.

## Step 5 - turn it on

```bash
.venv\Scripts\python -m daily_agent daemon start     # Windows
.venv/bin/python -m daily_agent daemon start          # Linux/macOS
```

Now open Telegram and message your bot anything - `what can you do?`.
That's it: you are talking to your own agent.

After a reboot the agent sleeps - run `daemon start` again. To stop it:
`daemon stop`.

## Things to try

- `research best used cars under $5000` - multi-round web research with a report
- `summarize https://some-news-site.com` - any page, explained in plain language
- `remember that I hate mornings` - it stores facts about you permanently
- `remind me on Friday to pay the internet bill` - reminders ping you on Telegram
- `factcheck` - paste any AI text and get a hallucination report

## Optional: your mail and calendar

The agent can also read your Gmail, draft replies and manage your Google
Calendar - with a button tap for every send. That needs an app password and one
Google Cloud file: follow **SETUP.md**, sections 1 and 2. Totally optional -
everything above works without it.

## If something goes wrong

| Symptom | Fix |
|---|---|
| `python` is not recognized | Reinstall Python with **Add to PATH** ticked, reopen the terminal |
| `No module named ...` | You used the system python - use the venv one: `.venv\Scripts\python` |
| Bot never replies | Wrong chat id (re-check @userinfobot), or you never pressed START in the bot chat |
| `Saved, but the test message failed` | Open your bot's chat in Telegram, press START, run step 4 again |
| Telegram answers 409 | Your bot is running in another window - close it, wait a minute, retry |
| First answer is slow | The model is loading (~30 s the first time per session) - normal |

More in the **Troubleshooting** table at the bottom of SETUP.md.

## Your data

Everything lives on your disk: `.env` (your keys) and `daily_agent/data/`
(memory, logs, credentials) are ignored by git and never leave your PC. The
bot answers **only your chat id** - anyone else who finds it gets silence.
