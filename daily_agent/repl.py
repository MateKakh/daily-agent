"""Interactive chat: python -m daily_agent chat"""
from .agent.core import Agent, save_markdown, wants_markdown


def run_chat(starting_question=None):
    if starting_question:  # one-shot: scripted use, no questions asked
        agent = Agent()
    else:
        choice = input("Model: local (ollama) or cloud (openrouter)? [local]: ").strip().lower()
        try:
            agent = Agent(provider="cloud" if choice == "cloud" else "local")
        except RuntimeError as e:  # cloud chosen but key invalid -> stay local
            print(f"{e}\nFalling back to the local model.")
            agent = Agent(provider="local")
    messages = []

    def one_turn(text):
        nonlocal messages  # chat() returns the grown history, we rebind it
        messages.append({"role": "user", "content": text})
        reply, messages = agent.chat(messages)
        if wants_markdown(text):  # "in markdown" saves, "do not output in markdown" doesn't
            print(f"(saved as markdown: {save_markdown(reply)})")
        return reply

    if starting_question:
        print(one_turn(starting_question))
        return

    print("Daily agent chat. Type 'quit' or press Ctrl+C to exit.")
    for _id, title, notes, due_at in agent.store.due_reminders():
        print(f"  [REMINDER DUE] {title} (due {due_at}) {notes}")
    while True:
        try:
            user_input = input("you > ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nBye!")
            break
        if not user_input or user_input.lower() in ("quit", "exit"):
            if user_input:
                print("Bye!")
            break
        print(one_turn(user_input), "\n")
