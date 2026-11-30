"""Deep research sub-agent: plan queries, search, reflect, repeat, report."""
import json
import time
import re
from datetime import datetime

from . import config
from .webscrape import chat as ollama_chat
from .websearch import search as web_search


def ask(system, user):
    return ollama_chat(user, system, max_tokens=1500)  # native API: big context

PLANNER_PROMPT = """You plan web searches for a research task. You see the topic, the
queries already searched, and what was found so far. Decide what to search NEXT to fill
the biggest gaps. If the findings already cover the topic well, say done.
Respond with JSON only: {"queries": ["...", "..."], "done": false}"""

REPORTER_PROMPT = """You are a research writer. You get a topic and a set of findings
(web search snippets). Write a structured markdown report: a short answer first, then
key points with source names, then an honest "open questions" section if gaps remain.
Do not invent facts that are not in the findings."""


def get_json(text):
    text = re.sub(r"<think.*?</think\s*>", "", text, flags=re.S)  # thinking models
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 < end:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass
    return None  # unparseable - caller decides what to do


def research(topic, rounds=3):
    """Round 1 always searches the topic itself; the planner guides the rest."""
    findings = []
    queries_used = []

    def do_search(query):
        print(f"  [search] {query}")
        for attempt in (1, 2):  # ddgs occasionally rate-limits; one retry
            try:
                hits = web_search(query, 5)
                break
            except Exception as e:
                if attempt == 2:
                    print(f"    (skipping query - search failed: {e})")
                    hits = []
                    break
                time.sleep(3)
        for hit in hits:
            findings.append({"query": query, **hit})
        queries_used.append(query)

    do_search(topic)  # seed: no planner involved, always produces findings
    for _ in range(rounds - 1):
        context = "\n\n".join(f"- {f['title']}: {f['snippet']}" for f in findings[-15:])
        plan = get_json(ask(PLANNER_PROMPT,
                            f"Topic: {topic}\n\n"
                            f"Queries already searched: {queries_used}\n\n"
                            f"Findings so far:\n{context or 'nothing yet'}"))
        if not plan or plan.get("done") or not plan.get("queries"):
            break
        for query in plan["queries"][:3]:
            do_search(query)

    print(f"  [report] writing from {len(findings)} findings ...")
    evidence = "\n\n".join(f"{f['title']}\n{f['snippet']}\n({f['url']})" for f in findings)
    return ask(REPORTER_PROMPT, f"Topic: {topic}\n\nFindings:\n{evidence[:12_000]}")


def run_research(topic, rounds=3):
    report = research(topic, rounds)
    slug = topic.lower().replace(" ", "-")[:40]
    path = config.DATA_DIR / f"research_{slug}.md"
    header = f"# Research: {topic}\n\n{datetime.now():%Y-%m-%d %H:%M}\n\n"
    path.write_text(header + report, encoding="utf-8")
    print(report)
    print(f"\n(saved to {path})")
    return report
