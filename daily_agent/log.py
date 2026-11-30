"""One log file for everything the agent does: data/agent.log"""
from datetime import datetime

from . import config


def log(*parts):
    line = datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(p) for p in parts)
    try:
        with open(config.DATA_DIR / "agent.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass  # logging must never break the agent
