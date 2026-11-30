"""Web search via the ddgs package (no API key).

DuckDuckGo rate-limits bursts, so: retry with growing pauses, then fall
back to the wikipedia backend, which is slow-proof and great for facts.
"""
import time

from ddgs import DDGS


def _raw(query, n, backend):
    with DDGS() as ddg:
        return list(ddg.text(query, max_results=n, backends=backend))


def _clean(hits):
    """ddgs returns title/href/body - we use title/url/snippet everywhere."""
    return [{"title": h.get("title", ""), "snippet": h.get("body", ""),
             "url": h.get("href", "")} for h in hits]


def search(query, n=5, attempts=3):
    for attempt in range(attempts):
        try:
            hits = _raw(query, n, "auto")
            if hits:
                return _clean(hits)
        except Exception:
            pass
        if attempt < attempts - 1:
            time.sleep(2 + 2 * attempt)  # 2s, then 4s

    try:  # last resort: wikipedia is never rate-limited
        hits = _raw(query, n, "wikipedia")
        if hits:
            return _clean(hits)
    except Exception:
        pass
    return []  # honestly empty: caller decides how to report it
