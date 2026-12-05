"""The main agent: chat loop with tool calling via local Ollama."""
import json
import os
import re
from datetime import datetime

import requests
from dotenv import load_dotenv
from openai import OpenAI

from .. import config
from ..calendar import manager as calendar
from ..email import fetcher
from ..memory.store import Store
from ..websearch import search as web_search

load_dotenv()

CLOUD_MODEL = "openrouter/free"  # alternative: cloud instead of local

_NO_MARKDOWN = ("do not output in markdown", "don't output in markdown", "dont output in markdown",
                "do not use markdown", "don't use markdown", "dont use markdown",
                "no markdown", "not in markdown", "without markdown")


def wants_markdown(text):
    """True only if the user asks FOR markdown - negations win."""
    t = text.lower()
    if "markdown" not in t:
        return False
    return not any(neg in t for neg in _NO_MARKDOWN)


def save_markdown(text, name=None):
    """Write text as a .md file into the data folder; return the path."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = config.DATA_DIR / f"{name or 'output'}_{stamp}.md"
    path.write_text(text, encoding="utf-8")
    return path


def openrouter_client():
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        print("OPENROUTER_API_KEY is not set")
    elif not api_key.startswith("sk-"):
        print("OPENROUTER_API_KEY is not a valid API key")
    if not api_key or not api_key.startswith("sk-"):
        raise RuntimeError("Add a valid OPENROUTER_API_KEY to .env (it starts with 'sk-')")
    return OpenAI(base_url="https://openrouter.ai/api/v1", api_key=api_key)


OLLAMA_BASE = "http://localhost:11434"
_THINK = re.compile(r"<think.*?</think\s*>", flags=re.S)  # some models leak their reasoning


def ollama_agent_chat(model, messages, tools):
    """The local model via Ollama's native API. The OpenAI-compatible endpoint
    cannot set num_ctx, so long conversations overflow its small default - only
    the native one lets us raise the window (the sub-agents do the same)."""
    r = requests.post(f"{OLLAMA_BASE}/api/chat", timeout=300, json={
        "model": model, "messages": messages, "tools": tools,
        "think": False,  # without this thinking models reason instead of answering
        "stream": False, "options": {"num_ctx": 16_384}})
    r.raise_for_status()
    msg = r.json()["message"]
    out = {"role": "assistant", "content": _THINK.sub("", msg.get("content") or "")}
    if msg.get("tool_calls"):  # arguments arrive as a dict - the chat loop handles that
        out["tool_calls"] = [{"id": c.get("id"), "function": c["function"]}
                             for c in msg["tool_calls"]]
    return out


approve_hook = None  # the telegram bot sets this: fn(question) -> True/False.
                     # Without it, sensitive actions are approved in the terminal.

TOOL_RESULT_LIMIT = 4000  # chars fed back to the model - reports would otherwise
                         # blow the local model's context and it answers nothing


def _limit(text, limit=TOOL_RESULT_LIMIT):
    text = str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n\n... (truncated - the full text is too long for the model; " \
           "summarize what you have and point the user to the rest)"

SYSTEM_PROMPT = """You are the user's personal daily-life assistant. You can read their email,
manage their calendar, store memories, track reminders, and search the web.
Today's date is {today} ({weekday}).

Rules:
- Use the provided tools when the request needs data or an action; do not invent facts.
- ANY question about current events, sports results, prices, releases, people's recent
  status ("is X retired", "what is the latest...") - ALWAYS call web_search FIRST. Your
  training data is outdated; never answer these from memory. If results contradict your
  memory, trust the results - they are newer.
- After web_search: give a concrete answer from the snippets. If they are not enough,
  call scrape_website on the most relevant result URL. Never answer vaguely or tell the
  user to go look elsewhere - dig until you have the answer.
- When the user says "remember that ...", call remember(). For questions about stored facts or
  preferences ("what do I like", "what did I tell you"), call recall() FIRST before answering.
- Free/busy questions ("am I free at...", "do I have anything on Monday") mean the CALENDAR:
  call get_upcoming_events (with a larger n if the asked day is further ahead) and answer ONLY
  from what it returns. Never mix in emails or memories for these.
- When asked to create an appointment, extract date, time and duration from context; if a
  detail is genuinely missing, ask instead of guessing.
- For reminders use ISO local datetimes (YYYY-MM-DDTHH:MM:SS).
- Be concise. Answer in the user's language.
"""


class Agent:
    SENSITIVE = {"create_calendar_event"}  # these always ask the user first

    def __init__(self, store: Store | None = None, provider: str | None = None):
        self.store = store or Store()
        provider = provider or os.getenv("PROVIDER", "local")
        self.cloud = provider == "cloud"
        if self.cloud:  # alternative: OpenRouter instead of Ollama
            self.client = openrouter_client()
            self.model = CLOUD_MODEL
        else:  # default: local and private
            self.model = "qwen3.5:9b"  # change this to switch models - any name from `ollama list`

    # ---- tools ----
    def _fetch_mail(self, args):
        if not config.email_configured():
            return ("Gmail is not configured - tell the user to add GMAIL_ADDRESS and "
                    "GMAIL_APP_PASSWORD to .env (see SETUP.md section 1).")
        mails = fetcher.fetch_unread()
        added = sum(1 for m in mails if self.store.add_mail(m))
        return (f"Fetched {len(mails)} mails, {added} new. Subjects: "
                + "; ".join(m.subject for m in mails))

    def _search_mail(self, args):
        hits = self.store.search(args["query"], k=args.get("k", 5))
        return json.dumps(hits, ensure_ascii=False) if hits else "No matching documents."

    def _create_event(self, args):
        ref = calendar.create_event(
            title=args["title"], start=args["start"],
            duration_min=args.get("duration_min", 60),
            location=args.get("location", ""), notes=args.get("notes", ""))
        self.store.add_event_note(args["title"],
                                  f"Scheduled event '{args['title']}' at {args['start']}. {args.get('notes', '')}")
        return f"Event created: {ref} ({args['title']} at {args['start']})"

    def _upcoming_events(self, args):
        events = calendar.upcoming(args.get("n", 10))
        return json.dumps(events, ensure_ascii=False) if events else "Calendar is empty."

    def _remember(self, args):
        self.store.add_memory(args["content"], args.get("tag", "fact"))
        return f"Remembered: {args['content']}"

    def _recall(self, args):
        hits = self.store.search(args["query"], k=args.get("k", 5))
        memories = [h for h in hits if h["kind"] in ("memory", "event", "mail")]
        return json.dumps(memories, ensure_ascii=False) if memories else "No stored memories match."

    def _add_reminder(self, args):
        rid = self.store.add_reminder(args["title"], args["due"], args.get("notes", ""))
        return f"Reminder #{rid} set: {args['title']} due {args['due']}"

    def _check_reminders(self, args):
        due = self.store.due_reminders()
        upcoming = self.store.upcoming_reminders(args.get("n", 5))
        lines = [f"DUE NOW: {t} (due {d}) {n}".strip() for _id, t, n, d in due]
        lines += [f"upcoming: {t} at {d}" for _id, t, _n, d in upcoming]
        return "\n".join(lines) if lines else "No reminders due or upcoming."

    def _scrape_website(self, args):
        from ..webscrape import pipeline  # heavy import, only when used
        result = pipeline(args["url"])
        preview = json.dumps(result["structured"], ensure_ascii=False)
        return f"DESCRIPTION:\n{result['description']}\n\nSTRUCTURED DATA:\n{preview[:3000]}"

    def _analyze_website(self, args):
        from ..analyze import summarize
        return summarize(args["url"])

    def _deep_research(self, args):
        from ..deepresearch import research  # heavy: many searches + LLM rounds
        report = research(args["topic"], rounds=args.get("rounds", 3))
        # the full report is already saved as a file - the model only needs the core
        return _limit(report, 3000) + "\n\n(ask the user to open the saved report file for details)"

    def _factcheck(self, args):
        from ..factcheck import check
        return _limit(check(args["draft"], args.get("sources", ""), args.get("constraints", "")),
                      3000) + "\n\n(this was cut to the first part - report the findings so far)"

    def _save_markdown(self, args):
        return f"Saved as markdown: {save_markdown(args['text'], args.get('name'))}"

    def _web_search(self, args):
        return json.dumps(web_search(args["query"]), ensure_ascii=False)

    def _property_search(self, args):
        from ..property.models.schemas import SearchRequest
        from ..property.services.search_service import SearchService
        service = SearchService()
        try:
            page = service.search_by_name(
                SearchRequest(first_name=args.get("first_name", ""),
                              last_name=args["last_name"]),
                aggregate=True)  # merge up to 5 pages: the full picture in one call
            return json.dumps(page.model_dump(), ensure_ascii=False)
        finally:
            service.close()

    def _property_cadcode(self, args):
        from ..property.services.search_service import SearchService
        service = SearchService()
        try:
            info = service.lookup_cadastral(args["cadastral_code"])
            return json.dumps(info.model_dump(), ensure_ascii=False)
        finally:
            service.close()

    TOOLS = [
        {"type": "function", "function": {
            "name": "fetch_mail", "description": "Fetch unread emails from the inbox into the knowledge base. Call this when the user wants their mail or a fresh daily digest.",
            "parameters": {"type": "object", "properties": {}}},
        },
        {"type": "function", "function": {
            "name": "search_mail", "description": "Semantic search over all stored emails and event notes. Use for questions like 'what did the dentist write' or 'any invoices recently'.",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string"}, "k": {"type": "integer", "default": 5}},
                "required": ["query"]}},
        },
        {"type": "function", "function": {
            "name": "create_calendar_event",
            "description": "Create an appointment in the user's calendar. SENSITIVE - requires user approval, which happens automatically.",
            "parameters": {"type": "object", "properties": {
                "title": {"type": "string"},
                "start": {"type": "string", "description": "ISO 8601 datetime, e.g. 2026-06-13T10:00:00"},
                "duration_min": {"type": "integer", "default": 60},
                "location": {"type": "string", "default": ""},
                "notes": {"type": "string", "default": ""}},
                "required": ["title", "start"]}},
        },
        {"type": "function", "function": {
            "name": "get_upcoming_events", "description": "List the next calendar events.",
            "parameters": {"type": "object", "properties": {
                "n": {"type": "integer", "default": 10}}}},
        },
        {"type": "function", "function": {
            "name": "remember",
            "description": "Save a permanent memory: a fact about the user, a preference, or an important note. Use when the user says 'remember that...' or states something worth keeping.",
            "parameters": {"type": "object", "properties": {
                "content": {"type": "string", "description": "One self-contained sentence, e.g. 'User's gym day is Saturday'"},
                "tag": {"type": "string", "enum": ["fact", "preference", "note"], "default": "fact"}},
                "required": ["content"]}},
        },
        {"type": "function", "function": {
            "name": "recall", "description": "Search stored memories, facts and preferences. Use when you need information the user told you before.",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string"}}, "required": ["query"]}},
        },
        {"type": "function", "function": {
            "name": "add_reminder", "description": "Add a reminder that will notify when due. Use for bills, deadlines, follow-ups.",
            "parameters": {"type": "object", "properties": {
                "title": {"type": "string"},
                "due": {"type": "string", "description": "ISO local datetime YYYY-MM-DDTHH:MM:SS"},
                "notes": {"type": "string", "default": ""}},
                "required": ["title", "due"]}},
        },
        {"type": "function", "function": {
            "name": "check_reminders", "description": "What reminders are due now or upcoming soon.",
            "parameters": {"type": "object", "properties": {
                "n": {"type": "integer", "default": 5}}}},
        },
        {"type": "function", "function": {
            "name": "web_search", "description": "Search the web; returns titles, snippets and URLs which you must summarize for the user. Use for weather, news, prices, anything current.",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string"}}, "required": ["query"]}},
        },
        {"type": "function", "function": {
            "name": "search_property_by_name",
            "description": "Search the official Georgian public-registry (NAPR) applications by owner name. Returns registration applications matching the person. Use when the user asks about property in Georgia, who owns what, or real-estate applications. The results carry disclaimers - repeat them to the user.",
            "parameters": {"type": "object", "properties": {
                "first_name": {"type": "string", "description": "optional, empty for surname-only"},
                "last_name": {"type": "string", "description": "Georgian or Latin letters"}},
                "required": ["last_name"]}},
        },
        {"type": "function", "function": {
            "name": "lookup_cadastral",
            "description": "Look up a Georgian cadastral code (format NN.NN.NN.NNN, e.g. 69.04.71.558) at my.gov.ge: returns the address and the current owners. Use when the user gives a cadastral code or asks who owns a specific parcel.",
            "parameters": {"type": "object", "properties": {
                "cadastral_code": {"type": "string"}},
                "required": ["cadastral_code"]}},
        },
        {"type": "function", "function": {
            "name": "scrape_website",
            "description": "Scrape any website: fetches the page, extracts structured JSON of its contents, and returns a natural-language description. Use when the user gives a URL to analyze or asks to scrape a site.",
            "parameters": {"type": "object", "properties": {
                "url": {"type": "string", "description": "full URL starting with http"}},
                "required": ["url"]}},
        },
        {"type": "function", "function": {
            "name": "analyze_website",
            "description": "Analyze a website: scrape it, filter and sort the important items (price, condition...), score them and return a ranked report with links. Use when the user asks to analyze, filter, rank or find the best items on a site.",
            "parameters": {"type": "object", "properties": {
                "url": {"type": "string", "description": "full URL starting with http"}},
                "required": ["url"]}},
        },
        {"type": "function", "function": {
            "name": "deep_research",
            "description": "Multi-round web research on any topic: plans searches, reads results, repeats until the picture is complete, and returns a structured report with sources. Use for questions needing depth, comparisons or 'look into X properly' requests.",
            "parameters": {"type": "object", "properties": {
                "topic": {"type": "string"},
                "rounds": {"type": "integer", "default": 3}},
                "required": ["topic"]}},
        },
        {"type": "function", "function": {
            "name": "check_hallucinations",
            "description": "Validate AI-generated text for hallucinations: fabricated facts, source drift, math errors, contradictions, bias. Returns a severity-ranked findings report with fixes. Use when the user gives text to check, verify, or fact-check.",
            "parameters": {"type": "object", "properties": {
                "draft": {"type": "string", "description": "the AI-generated text to validate"},
                "sources": {"type": "string", "description": "optional sources the draft is based on"},
                "constraints": {"type": "string", "description": "optional audience/strictness/citation policy"}},
                "required": ["draft"]}},
        },
        {"type": "function", "function": {
            "name": "save_markdown",
            "description": "Save text as a markdown file in the data folder. Use when the user asks to save something as markdown or as a .md file.",
            "parameters": {"type": "object", "properties": {
                "text": {"type": "string", "description": "the content to save"},
                "name": {"type": "string", "description": "optional file name, e.g. 'messi_report'"}},
                "required": ["text"]}},
        },
    ]

    def run_tool(self, name, args):
        handlers = {
            "fetch_mail": self._fetch_mail, "search_mail": self._search_mail,
            "create_calendar_event": self._create_event,
            "get_upcoming_events": self._upcoming_events,
            "remember": self._remember, "recall": self._recall,
            "add_reminder": self._add_reminder,
            "check_reminders": self._check_reminders,
            "web_search": self._web_search,
            "search_property_by_name": self._property_search,
            "lookup_cadastral": self._property_cadcode,
            "scrape_website": self._scrape_website,
            "analyze_website": self._analyze_website,
            "deep_research": self._deep_research,
            "check_hallucinations": self._factcheck,
            "save_markdown": self._save_markdown,
        }
        from ..log import log
        log("tool:", name, args)
        if name in self.SENSITIVE:
            question = f"{name} {json.dumps(args, ensure_ascii=False)}"
            if approve_hook:  # telegram bot mode: approval by buttons, not input()
                ok = approve_hook(question) is True
            else:
                print(f"\n  *** SENSITIVE ACTION ***  {name}")
                print(f"  arguments: {question}")
                ok = input("  Approve? [y/N]: ").strip().lower() == "y"
                print()
            if not ok:
                return "The user did NOT approve this action. Do not retry it; ask what to change."
        try:
            return _limit(handlers[name](args))
        except Exception as e:
            return f"ERROR running {name}: {e}"  # the model sees failures too

    # ---- chat loop ----
    def _complete(self, messages):
        if self.cloud:
            response = self.client.chat.completions.create(
                model=self.model, messages=messages, tools=self.TOOLS)
            return response.choices[0].message.model_dump()
        return ollama_agent_chat(self.model, messages, self.TOOLS)

    def chat(self, messages, max_rounds=5):
        messages = list(messages)
        if not any(m.get("role") == "system" for m in messages):
            now = datetime.now()
            messages.insert(0, {"role": "system", "content": SYSTEM_PROMPT.format(
                today=now.date().isoformat(), weekday=now.strftime("%A"))})

        for _ in range(max_rounds):
            msg = self._complete(messages)
            messages.append(msg)
            if not msg.get("tool_calls"):
                reply = (msg.get("content") or "").strip()
                if reply:  # a local model flooded with tool data sometimes
                    return reply, messages  # returns empty text - never show nothing
                tool_results = [m["content"] for m in messages
                                if m.get("role") == "tool" and m.get("content")]
                if tool_results:  # last resort: give the user the raw result
                    return ("(the model wrote no summary - raw result)\n\n"
                            + tool_results[-1][:1500]), messages
                return "(the model returned an empty answer - try rephrasing)", messages
            for call in msg["tool_calls"]:
                fn = call["function"]["name"]
                raw = call["function"].get("arguments", "{}")
                args = json.loads(raw) if isinstance(raw, str) else (raw or {})
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": self.run_tool(fn, args)})
        return "(stopped after too many tool rounds)", messages
