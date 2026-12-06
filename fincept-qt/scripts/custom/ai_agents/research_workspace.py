"""AI Research Workspace persistence (P3.7).

One SQLite table for research sessions, so the existing AI surfaces (AiChat,
Agent Studio) can list, reopen, cancel or rerun an analysis without a second
chat system.

    ws = ResearchWorkspace("research.db")
    s = ws.start("Volatility 75 Index", category="synthetic", timeframes=["H4", "M1"])
    ws.save(s["id"], result=decision_payload)
    ws.rerun(s["id"])           # new pending session, same inputs
    ws.cancel(s["id"])
    ws.list()
"""

from __future__ import annotations

import json
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS research_sessions (
    id           TEXT PRIMARY KEY,
    instrument   TEXT NOT NULL,
    category     TEXT,
    timeframes   TEXT,
    as_of        TEXT,
    context_hash TEXT,
    status       TEXT NOT NULL DEFAULT 'pending',
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    parent_id    TEXT,
    created_at   TEXT,
    updated_at   TEXT,
    result       TEXT,
    error        TEXT
);
CREATE INDEX IF NOT EXISTS idx_research_status ON research_sessions(status);
CREATE INDEX IF NOT EXISTS idx_research_created ON research_sessions(created_at);
"""

STATUSES = ("pending", "running", "completed", "cancelled", "failed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def default_path() -> Path:
    import os
    root = os.environ.get("FINCEPT_DATA_DIR")
    if root:
        return Path(root) / "research.db"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "com.fincept.terminal.community" / "research.db"


class ResearchWorkspace:
    def __init__(self, path=None):
        self.path = str(path) if path else ":memory:"
        if path:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(research_sessions)")}
        if "cancel_requested" not in columns:  # migrate a DB from the first version
            self._conn.execute("ALTER TABLE research_sessions ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- writes ---------------------------------------------------------
    def start(self, instrument: str, category: str = "fx", timeframes=None,
              as_of: str = "", context_hash: str = "", parent_id: str | None = None) -> dict:
        session_id = uuid.uuid4().hex
        now = _now()
        self._conn.execute(
            """INSERT INTO research_sessions
               (id, instrument, category, timeframes, as_of, context_hash, status,
                parent_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
            (session_id, instrument, category,
             json.dumps(list(timeframes or [])), as_of, context_hash, parent_id, now, now))
        self._conn.commit()
        return self.get(session_id)

    def save(self, session_id: str, result: dict | None = None,
             status: str = "completed", error: str = "") -> dict | None:
        if status not in STATUSES:
            raise ValueError(f"unknown status {status}")
        self._conn.execute(
            "UPDATE research_sessions SET status = ?, result = ?, error = ?, updated_at = ? WHERE id = ?",
            (status, json.dumps(result, ensure_ascii=False) if result is not None else None,
             error, _now(), session_id))
        self._conn.commit()
        return self.get(session_id)

    def cancel(self, session_id: str) -> dict | None:
        """Mark the session cancelled AND request the running execution to stop."""
        self._conn.execute(
            "UPDATE research_sessions SET status = 'cancelled', cancel_requested = 1, updated_at = ? WHERE id = ?",
            (_now(), session_id))
        self._conn.commit()
        return self.get(session_id)

    def cancel_requested(self, session_id: str) -> bool:
        row = self._conn.execute("SELECT cancel_requested FROM research_sessions WHERE id = ?",
                                 (session_id,)).fetchone()
        return bool(row and row["cancel_requested"])

    def execute_session(self, session_id: str, context: dict, llm_fn, config=None) -> dict | None:
        """Run the research team for a session, honouring cancel() during the run."""
        from research_team import run_research

        if not self.get(session_id):
            return None
        self.save(session_id, status="running")
        result = run_research(context, llm_fn, config,
                              cancel=lambda: self.cancel_requested(session_id))
        status = "cancelled" if self.cancel_requested(session_id) else "completed"
        return self.save(session_id, result=result, status=status)

    def rerun(self, session_id: str) -> dict | None:
        parent = self.get(session_id)
        if not parent:
            return None
        return self.start(parent["instrument"], parent["category"], parent["timeframes"],
                          parent["as_of"], parent["context_hash"], parent_id=session_id)

    # ---- reads ----------------------------------------------------------
    def get(self, session_id: str) -> dict | None:
        row = self._conn.execute("SELECT * FROM research_sessions WHERE id = ?",
                                 (session_id,)).fetchone()
        return self._row(row) if row else None

    def list(self, limit: int = 20, status: str | None = None) -> list[dict]:
        sql = "SELECT * FROM research_sessions"
        params: list = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(int(limit))
        return [self._row(row) for row in self._conn.execute(sql, params).fetchall()]

    def count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM research_sessions").fetchone()[0])

    def _row(self, row: sqlite3.Row) -> dict:
        data = dict(row)
        data["timeframes"] = json.loads(data.get("timeframes") or "[]")
        data["result"] = json.loads(data["result"]) if data.get("result") else None
        data["cancel_requested"] = bool(data.get("cancel_requested"))
        return data
