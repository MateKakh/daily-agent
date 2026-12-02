"""Command line entry points."""
import sys

USAGE = """
usage: python -m daily_agent <command>

  chat [question]      talk to the main agent
  digest                morning routine (mail -> events -> approval -> digest)
  scrape <url>          fetch a page, structure and describe it
  analyze <url>...     filter, score and rank a page's items
  research <topic>     multi-round web research with a final report
  factcheck            paste AI text - get a hallucination report
  autoreply            draft replies to unread mail (asks before sending)
  route                check new mail for appointments -> calendar (asks first)
  telegram             connect YOUR telegram (token + chat id), then chat with the bot
  knowledge <file>     add a text file to the knowledge base
  property <name>      search the Georgian property registry by owner name
  daemon start|stop|status|run   background automation engine (run = foreground)
  runs [--failed]       job history
"""


def main():
    try:  # Windows console + emoji = pain without this
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    mode = sys.argv[1] if len(sys.argv) > 1 else ""  # no command = show help, run nothing

    from .log import log
    log("command:", " ".join(sys.argv[1:]) or "(none)")

    if mode == "digest":
        from .agent.graph import run_morning
        run_morning()

    elif mode == "chat":
        from .repl import run_chat
        run_chat(" ".join(sys.argv[2:]) or None)

    elif mode == "scrape":
        from .webscrape import pipeline
        url = sys.argv[2] if len(sys.argv) > 2 else input("Input full URL: ").strip()
        result = pipeline(url)
        print(result["description"])
        print(result["structured"])  # a dict; python prints it fine on its own

    elif mode == "analyze":
        from .analyze import run_workflow
        run_workflow(sys.argv[2:] or [input("Enter a URL to summarize: ").strip()])

    elif mode == "research":
        from .deepresearch import run_research
        topic = " ".join(sys.argv[2:]) or input("Research topic: ").strip()
        run_research(topic)

    elif mode == "factcheck":
        from .factcheck import run_check
        run_check()

    elif mode == "autoreply":
        from .autoreply import run_autoreply
        run_autoreply()

    elif mode == "route":
        from .emailcal import run_router
        print(run_router())

    elif mode == "knowledge":
        from .memory.store import Store
        path = sys.argv[2]
        Store().add_knowledge(path.replace("\\", "/").split("/")[-1], open(path, encoding="utf-8").read())
        print(f"Learned: {path}")

    elif mode == "property":
        from .property.models.schemas import SearchRequest
        from .property.services.search_service import SearchService
        words = sys.argv[2:]
        if not words:
            print("usage: agent property <first last>   (or just <last>)")
            return
        first = words[0] if len(words) > 1 else ""
        last = words[1] if len(words) > 1 else words[0]
        service = SearchService()
        try:
            page = service.search_by_name(
                SearchRequest(first_name=first, last_name=last), aggregate=True)
        finally:
            service.close()
        print(f"\n{page.total} registry applications for {(first + ' ' + last).strip()}\n")
        for item in page.items[:20]:
            print(f"  {item.reg_number} | {item.reg_date} | {item.status} | {item.address}")
        if page.total > len(page.items):
            print(f"\n  ...and {page.total - len(page.items)} more - ask the agent in chat")
        print("\n  " + page.disclaimers[0])

    elif mode == "telegram":
        from .notify import setup
        setup()

    elif mode == "daemon":
        from . import engine
        sub = sys.argv[2] if len(sys.argv) > 2 else "status"
        if sub == "start":
            engine.daemon_start()
        elif sub == "stop":
            engine.daemon_stop()
        elif sub == "run":
            engine.build_default_engine().loop()  # foreground, e.g. for Task Scheduler
        else:
            engine.daemon_status()

    elif mode == "runs":
        from .engine import Engine
        for row in Engine().recent_runs(failed_only="--failed" in sys.argv):
            print(f"{row[1]}  {row[0]:<16} {row[3]:<8} {row[4] or row[5] or ''}")

    else:
        print(USAGE)
