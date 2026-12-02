"""Opt-in local SQLite search history.

Stores ONLY what the local user searched for (first name, last name, timestamp,
result count). Application records and personal data of third parties are never
persisted. Disabled unless SAVE_SEARCH_HISTORY=true.
"""

import sqlite3
import threading
from datetime import datetime, timezone

from ..core.config import Settings
from ..core.logging import get_logger
from ..models.schemas import HistoryEntry

logger = get_logger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    total INTEGER NOT NULL DEFAULT 0,
    pages_seen INTEGER NOT NULL DEFAULT 0
)
"""


class SearchHistory:
    def __init__(self, settings: Settings) -> None:
        self.enabled = settings.save_search_history
        self.path = settings.db_path
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        if self.enabled:
            self._conn = sqlite3.connect(self.path)
            self._conn.execute(_SCHEMA)
            self._conn.commit()
            logger.info("search history enabled", extra={"event_data": {"path": self.path}})

    def record(self, first_name: str, last_name: str, total: int, pages_seen: int) -> None:
        if not (self.enabled and self._conn is not None):
            return
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO searches (first_name, last_name, created_at, total, pages_seen)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    first_name,
                    last_name,
                    datetime.now(timezone.utc).isoformat(),
                    total,
                    pages_seen,
                ),
            )

    def recent(self, limit: int = 50) -> list[HistoryEntry]:
        if not (self.enabled and self._conn is not None):
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, first_name, last_name, created_at, total, pages_seen"
                " FROM searches ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            HistoryEntry(
                id=r[0], first_name=r[1], last_name=r[2],
                created_at=r[3], total=r[4], pages_seen=r[5],
            )
            for r in rows
        ]

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
