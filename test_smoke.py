"""DEV ONLY smoke test: run the morning graph and approve all events.

Not part of the app. If Gmail is not configured it runs on SIMULATED mail,
which lands in your real memory store - purge with:  daily_agent/store reset
"""
import tempfile

from langgraph.checkpoint.sqlite import SqliteSaver

from daily_agent.agent.graph import build_app


def main():
    # checkpoints in a throwaway file, never in the project folder
    tmp = tempfile.mkdtemp(prefix="daily_agent_smoke_")
    with SqliteSaver.from_conn_string(f"{tmp}/checkpoints.sqlite") as saver:
        app = build_app(checkpointer=saver)
        cfg = {"configurable": {"thread_id": "smoke-test"}}
        state = app.invoke({}, cfg)

        print("PAUSED at:", app.get_state(cfg).next)
        proposed = state.get("proposed_events", [])
        for e in proposed:
            print(f"  proposed: {e['title']} @ {e['start']}")

        app.update_state(cfg, {"approved_events": proposed})
        state = app.invoke(None, cfg)

        print("\ncreated:", state["created"])
        print("\n" + state["digest"])


if __name__ == "__main__":
    main()
