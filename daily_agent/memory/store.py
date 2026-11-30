"""Memory: SQLite + embeddings. Mails, facts, reminders, event notes."""
import json
import re
import time
import sqlite3
from datetime import datetime, timezone

import numpy as np
import requests

from .. import config

OLLAMA = "http://localhost:11434"
EMBED_MODEL = "nomic-embed-text"  # change this to switch embedding models
EMOJI = re.compile(  # ollama's embedder 500s on emoji - strip them before embedding
    "[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS embeddings (
    doc_id TEXT PRIMARY KEY REFERENCES documents(doc_id) ON DELETE CASCADE,
    vector BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    notes TEXT DEFAULT '',
    due_at TEXT NOT NULL,
    done INTEGER DEFAULT 0
);
"""


class Store:
    def __init__(self, db_path=None):
        db_path = db_path or (config.DATA_DIR / "agent.sqlite3")
        self.db = sqlite3.connect(str(db_path))
        self.db.executescript(_SCHEMA)
        self._matrix = None
        self._ids = []

    def _embed(self, texts):
        vectors = []
        for text in texts:
            prompt = EMOJI.sub("", text)[:2000]  # first 2000 chars are plenty for search
            while True:  # the embedder has a hidden token limit; halve until it fits
                try:
                    r = requests.post(f"{OLLAMA}/api/embeddings", json={
                        "model": EMBED_MODEL, "prompt": prompt}, timeout=120)
                    r.raise_for_status()
                    vectors.append(r.json()["embedding"])
                    break
                except requests.RequestException:
                    if len(prompt) < 200:
                        raise  # short prompt still failing: a real problem
                    prompt = prompt[:len(prompt) // 2]
        return np.asarray(vectors, dtype=np.float32)

    def _add_doc(self, doc_id, kind, title, content, created_at):
        vec = self._embed([content])
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO documents VALUES (?,?,?,?,?)",
                            (doc_id, kind, title, content, created_at))
            self.db.execute("INSERT OR IGNORE INTO embeddings VALUES (?,?)",
                            (doc_id, json.dumps(vec[0].tolist())))
        self._matrix = None  # cache is stale now

    def add_mail(self, mail):
        if self.exists("mail", mail.uid):
            return False
        content = f"From: {mail.from_addr}\nSubject: {mail.subject}\n{mail.body}"
        self._add_doc(f"mail:{mail.uid}", "mail", mail.subject, content, mail.received_at)
        return True

    def add_memory(self, content, tag="fact"):
        doc_id = f"memory:{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
        self._add_doc(doc_id, "memory", tag, content,
                      datetime.now(timezone.utc).isoformat())
        return doc_id

    def add_event_note(self, title, content):
        doc_id = f"event:{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
        self._add_doc(doc_id, "event", title, content,
                      datetime.now(timezone.utc).isoformat())

    def add_knowledge(self, title, content):
        """Company/personal knowledge base entry, retrievable by search()."""
        doc_id = f"knowledge:{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
        self._add_doc(doc_id, "knowledge", title, content,
                      datetime.now(timezone.utc).isoformat())

    def memories(self):
        return self.db.execute(
            "SELECT title, content FROM documents WHERE kind='memory' "
            "ORDER BY created_at DESC").fetchall()

    def exists(self, kind, uid):
        return self.db.execute("SELECT 1 FROM documents WHERE doc_id=?",
                               (f"{kind}:{uid}",)).fetchone() is not None

    def mark(self, kind, uid):
        """Lightweight marker (no embedding): this uid was handled by 'kind'."""
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO documents VALUES (?,?,?,?,?)",
                (f"{kind}:{uid}", kind, "", "",
                 datetime.now(timezone.utc).isoformat()))

    # ---- semantic search ----
    def _load_matrix(self):
        rows = self.db.execute(
            "SELECT d.doc_id, e.vector FROM embeddings e JOIN documents d USING(doc_id) "
            "ORDER BY d.doc_id").fetchall()
        self._ids = [r[0] for r in rows]
        self._matrix = (np.asarray([json.loads(r[1]) for r in rows], dtype=np.float32)
                        if rows else None)

    def search(self, query, k=5):
        if self._matrix is None or self.db.execute(
                "SELECT COUNT(*) FROM embeddings").fetchone()[0] != len(self._ids):
            self._load_matrix()
        if self._matrix is None:
            return []
        q = self._embed([query])[0]
        norms = np.linalg.norm(self._matrix, axis=1) * np.linalg.norm(q)
        norms[norms == 0] = 1e-9
        sims = (self._matrix @ q) / norms
        out = []
        for i in np.argsort(-sims)[:k]:
            doc_id, kind, title, content, created = self.db.execute(
                "SELECT doc_id, kind, title, content, created_at FROM documents WHERE doc_id=?",
                (self._ids[i],)).fetchone()
            out.append({"doc_id": doc_id, "kind": kind, "title": title,
                        "content": content[:600], "created_at": created,
                        "score": round(float(sims[i]), 3)})
        return out

    # ---- reminders ----
    def add_reminder(self, title, due_at, notes=""):
        with self.db:
            cur = self.db.execute("INSERT INTO reminders (title, notes, due_at) VALUES (?,?,?)",
                                  (title, notes, due_at))
        return cur.lastrowid

    def due_reminders(self):
        now = datetime.now().isoformat(timespec="seconds")
        return self.db.execute(
            "SELECT id, title, notes, due_at FROM reminders "
            "WHERE done=0 AND due_at <= ? ORDER BY due_at", (now,)).fetchall()

    def upcoming_reminders(self, n=5):
        now = datetime.now().isoformat(timespec="seconds")
        return self.db.execute(
            "SELECT id, title, notes, due_at FROM reminders "
            "WHERE done=0 AND due_at > ? ORDER BY due_at LIMIT ?", (now, n)).fetchall()

    def done_reminder(self, reminder_id):
        with self.db:
            self.db.execute("UPDATE reminders SET done=1 WHERE id=?", (reminder_id,))

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
