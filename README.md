# Daily Agent

A local-first personal AI assistant: reads your Gmail, answers it, manages your
Google Calendar, remembers your facts, researches the web - with **your
approval** before anything leaves your machine. Runs on your own PC with local
models; your data never touches a third party.

## What it does

| Command | What happens |
|---|---|
| `agent chat` | talk to the main agent (16 tools: mail, calendar, memory, reminders, web, research, factcheck, Georgian property search) |
| `agent digest` | morning routine: fetch mail -> classify -> propose events -> you approve -> digest file |
| `agent autoreply` | for each new mail: summary + calendar availability + positive/negative drafts on Telegram, you pick |
| `agent route` | checks new mail for appointments, proposes calendar events |
| `agent analyze <url>` | summarizes any website |
| `agent scrape <url>` | extracts structured data from any website (stealth browser) |
| `agent research <topic>` | multi-round web research with a sourced report |
| `agent factcheck` | paste AI text, get a hallucination report |
| `agent knowledge <file>` | add a text file to the knowledge base |
| `agent property <name>` | search the Georgian property registry by owner name (official NAPR + my.gov.ge) |
| `agent telegram` | connect your Telegram (approvals arrive on your phone) |
| `agent daemon start/stop/status` | the background engine that runs everything on a schedule |
| `agent runs [--failed]` | job history |

The daemon, once started:

```
always on     telegram chat - message your bot, the agent answers with all tools
every 10 min  email sync
every 30 min  new mail -> summary + calendar check + 2 draft replies -> [Send positive]/[Send negative]/[Skip]
every 30 min  mail->calendar router -> Telegram -> [Approve]/[Skip]
daily 08:00   briefing file (calendar + reminders + fresh mail)
```

Nothing is ever sent or created without your tap. Rejected and expired requests
do nothing - the safe default is always "no". The bot only answers the chat id
in your `.env` - strangers who find it get no response.

## Requirements

- Windows / Linux / macOS
- Python 3.11 or newer
- [Ollama](https://ollama.com) running locally (free)
- ~8 GB free disk for the models, ideally a GPU (works on CPU, slower)

## Install (5 minutes)

```bash
# 1. get the code
git clone https://github.com/MateKakh/daily-agent.git     # or download and unzip
cd daily-agent

# 2. python environment
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt     # Windows
# or on Linux/macOS:  .venv/bin/pip install -r requirements.txt

# 3. the browser for scraping
.venv\Scripts\playwright install chromium

# 4. the local AI models, that I built this agent on(one-time, ~7 GB download)
ollama pull qwen3.5:9b
ollama pull nomic-embed-text:latest

# 5. your settings file
copy .env.example .env      # Windows    (Linux/macOS: cp .env.example .env)
```

```bash
# first run: the command list
.venv/bin/python -m daily_agent          # Windows: .venv\Scripts\python -m daily_agent

# chat with the agent
.venv/bin/python -m daily_agent chat
```

Chat, research, web search, scraping and fact-check work immediately with no
accounts. The mail features (digest, autoreply, route) need Gmail first -
see **SETUP.md**:

- Gmail (app password) -> mail, replies
- Google Calendar (one JSON file, one browser click) -> real events
- Telegram (bot token + chat id) -> approvals on your phone **and full chat:
  message the bot and the agent answers with all tools. Every message starts
  fresh - no conversation history is kept**
- OpenRouter (API key) -> cloud model alternative

## Changing the AI model

The model name sits in the code where it is used - look for the comment:

```python
model="qwen3.5:9b",  # change this to switch models - any name from `ollama list`
```

- `agent/core.py`  -> the main chat agent
- `agent/graph.py`  -> the morning digest
- `webscrape.py`, `analyze.py`, `deepresearch.py`, `factcheck.py`, `autoreply.py` -> the sub-agents
- `memory/store.py` -> the embedding model

## Project layout

```
daily_agent/
├── agent/core.py       the main agent: 14 tools + approval gate
├── agent/graph.py      morning routine (LangGraph, interruptible)
├── memory/store.py     the brain: SQLite + embeddings (mails, facts, reminders)
├── calendar/manager.py Google Calendar, or a local file until connected
├── email/fetcher.py    Gmail IMAP + SMTP
├── autoreply.py        email auto-responder (positive/negative drafts)
├── emailcal.py         email -> calendar router
├── deepresearch.py     multi-round web research
├── factcheck.py        hallucination detector
├── property/           Georgian property registry search (NAPR + my.gov.ge)
├── webscrape.py        stealth scraper + structurer + describer
├── analyze.py          website summarizer
├── engine.py, jobs.py  background scheduler + jobs
├── bot.py              the telegram chat (runs inside the daemon)
├── notify.py           Telegram approvals + poller
├── websearch.py        keyless web search with retry + wikipedia fallback
├── cli.py, repl.py    commands and chat
└── log.py              everything the agent does -> data/agent.log
```

All personal data lives in `daily_agent/data/` (gitignored): your memory
database, digests, briefings, logs, and Google credentials. Back up that one
folder and your assistant moves to a new machine intact.

## Privacy

Mail, memory and logs stay on your disk. Web search and scraping touch only the
pages you ask about. If you switch `PROVIDER=cloud` (OpenRouter), chat content
leaves your machine - that is the only case where it does.

**Sharing the project:** use git (`git push`) only. Never share a zip of your
working folder - it would include `.env` and `daily_agent/data/`, which hold
your passwords, tokens, mail memory and Google credentials. Git excludes them.

## License

Released under the [Apache License 2.0](LICENSE). You are free to use, modify
and distribute this project, as long as you keep the license and state what
you changed.

