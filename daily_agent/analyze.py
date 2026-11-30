"""Summarize any website with the local LLM."""
from .webscrape import chat as ollama_chat
from .webscrape import scraper_agent

system_prompt = """
You are an assistant that analyzes the contents of a website,
and provides a short summary, ignoring text that might be navigation related.
Respond in markdown. Do not wrap the markdown in a code block - respond just with the markdown.
"""

user_prompt_prefix = """
Here are the contents of a website.
Provide a short summary of this website.
If it includes news or announcements, then summarize these too.

"""


def messages_for(website_text):
    """Message list for the LLM."""
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt_prefix + website_text}
    ]


def summarize(url):
    """Fetch and summarize a website using the local Ollama."""
    page = scraper_agent(url)
    # native API, not the OpenAI one: only here can we raise the context
    # window (num_ctx) so big pages don't overflow the model
    return ollama_chat(user_prompt_prefix + page["text"], system_prompt, max_tokens=1000)


def run_workflow(urls):
    """Entry point from the CLI: summarize one or more URLs."""
    for url in urls:
        if not url.startswith("http"):
            url = "https://" + url
        print(f"\n=== Summarizing {url} ===")
        print(summarize(url))


if __name__ == "__main__":
    run_workflow([input("Enter a URL to summarize: ")])
