"""Scrape any page with a stealth browser, then structure and describe it with the LLM."""
import json
import re
from urllib.parse import urljoin

import requests
from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth

from . import config

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, "
      "like Gecko) Chrome/124.0.0.0 Safari/537.36")
NOISE = re.compile(r"<script.*?</script>|<style.*?</style>|<.*?>", flags=re.S)


def chat(prompt, system, json_mode=False, max_tokens=1500):
    r = requests.post("http://localhost:11434/api/chat", json={
        "model": "qwen3.5:9b",  # any name from `ollama list`
        "stream": False, "think": False,
        "format": "json" if json_mode else "",
        "options": {"num_ctx": 16_384, "temperature": 0, "num_predict": max_tokens},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": prompt}]}, timeout=600)
    r.raise_for_status()
    return r.json()["message"]["content"]


def scraper_agent(url, wait_ms=4000):
    if not url.startswith("http"):
        url = "https://" + url  # "athome.ge" -> "https://athome.ge"
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(user_agent=UA,
                                       viewport={"width": 1920, "height": 1080})
        Stealth().apply_stealth_sync(context)
        page = context.new_page()
        try:
            page.goto(url, timeout=60_000)
            page.wait_for_timeout(wait_ms)  # let the JavaScript render
            page.wait_for_load_state("networkidle", timeout=30_000)
            html = page.content()
        finally:
            browser.close()

    links = []
    for href in re.findall(r'<a[^>]+href="(.*?)"', html):
        full = urljoin(url, href.strip())
        if full.startswith("http") and full not in links:
            links.append(full)
    text = re.sub(r"\s+", " ", NOISE.sub(" ", html)).strip()
    return {"url": url, "text": text[:12_000], "links": links[:30]}


STRUCTURER_PROMPT = """You convert raw webpage content into clean structured JSON.
Detect what kind of page it is (table, listing, article) and pick sensible fields
(title, price, date, link... depending on the page). Extract AT MOST the 12 most
important items - quality over completeness. Respond with JSON only:
{"page_title": "...", "page_type": "...", "items": [{"field": "value"}]}"""

DESCRIBER_PROMPT = """You explain structured data from a scraped webpage to the user.
Write 3-6 bullet points: what the page contains, the most notable items or numbers,
and anything actionable. Be factual - only use what is in the data. Answer in English."""


def structurer_agent(page):
    body = page["text"]
    if page["links"]:
        body += "\n\nSome links on the page:\n" + "\n".join(page["links"])
    raw = chat(f"Webpage content from {page['url']}:\n\n{body}",
               STRUCTURER_PROMPT, json_mode=True, max_tokens=4000)
    try:
        structured = json.loads(raw)
        if isinstance(structured, dict):
            return structured
    except json.JSONDecodeError:
        pass
    return {"page_title": page["url"], "page_type": "unstructured",
            "items": [], "raw_excerpt": page["text"][:300]}


def describer_agent(structured, url):
    return chat(f"Structured data from {url}:\n\n{json.dumps(structured, ensure_ascii=False)}",
                DESCRIBER_PROMPT)


def pipeline(url):
    print(f"  [scraper] fetching {url} ...")
    page = scraper_agent(url)
    print("  [structurer] extracting structured JSON ...")
    structured = structurer_agent(page)
    print("  [describer] writing description ...")
    return {"url": url, "structured": structured,
            "description": describer_agent(structured, url)}
