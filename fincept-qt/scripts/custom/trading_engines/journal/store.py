"""Durable journal storage (SQLite, stdlib only).

One row per entry, with the canonical JSON payload kept alongside indexed
columns so filters stay fast and nothing is lost when the schema grows.
`external_id` makes imports idempotent: re-importing the same MT5 position
updates the row instead of duplicating it.

    store = JournalStore()                  # default app-data location
    store.add({"symbol": "EURUSD", ...})
    store.import_entries(entries, source="mt5")
    store.performance(start_equity=10000)
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Iterable

from performance import performance

_SCHEMA = """
CREATE TABLE IF NOT EXISTS journal_entries (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id   TEXT UNIQUE,
    symbol        TEXT,
    timeframe     TEXT,
    timestamp     TEXT,
    session       TEXT,
    setup         TEXT,
    bias          TEXT,
    entry         REAL,
    stop          REAL,
    target        REAL,
    risk          REAL,
    r_multiple    REAL,
    pnl           REAL,
    executed      INTEGER,
    exit_reason   TEXT,
    followed_plan INTEGER,
    notes         TEXT,
    tags          TEXT,
    source        TEXT,
    payload       TEXT NOT NULL,
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_journal_symbol    ON journal_entries(symbol);
CREATE INDEX IF NOT EXISTS idx_journal_session   ON journal_entries(session);
CREATE INDEX IF NOT EXISTS idx_journal_timeframe ON journal_entries(timeframe);
CREATE INDEX IF NOT EXISTS idx_journal_setup     ON journal_entries(setup);
CREATE INDEX IF NOT EXISTS idx_journal_time      ON journal_entries(timestamp);
"""


def default_db_path() -> Path:
    """Same root as the C++ AppPaths::root(), without needing Qt."""
    root = os.environ.get("FINCEPT_DATA_DIR")
    if root:
        return Path(root) / "journal.db"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "com.fincept.terminal.community" / "journal.db"


class JournalStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def add(self, entry: dict, source: str = "manual", external_id: str | None = None,
            pnl: float | None = None) -> int:
        payload = json.dumps(entry, ensure_ascii=False, sort_keys=True)
        tags = json.dumps(entry.get("tags", []), ensure_ascii=False)
        columns = dict(
            external_id=external_id,
            symbol=entry.get("symbol"),
            timeframe=entry.get("timeframe"),
            timestamp=entry.get("timestamp"),
            session=entry.get("session"),
            setup=entry.get("setup"),
            bias=entry.get("bias"),
            entry=entry.get("entry"),
            stop=entry.get("stop"),
            target=entry.get("target"),
            risk=entry.get("risk"),
            r_multiple=entry.get("r_multiple"),
            pnl=pnl if pnl is not None else entry.get("pnl"),
            executed=int(bool(entry.get("executed", False))),
            exit_reason=entry.get("exit_reason"),
            followed_plan=int(bool(entry.get("followed_plan", True))),
            notes=entry.get("notes"),
            tags=tags,
            source=source,
            payload=payload,
        )
        if external_id:
            existing = self._conn.execute(
                "SELECT id FROM journal_entries WHERE external_id = ?", (external_id,)
            ).fetchone()
            if existing:
                columns.pop("external_id")
                assignments = ", ".join(f"{key} = :{key}" for key in columns)
                columns["row_id"] = existing["id"]
                self._conn.execute(
                    f"UPDATE journal_entries SET {assignments} WHERE id = :row_id", columns
                )
                self._conn.commit()
                return int(existing["id"])
        names = ", ".join(columns)
        placeholders = ", ".join(f":{key}" for key in columns)
        cur = self._conn.execute(
            f"INSERT INTO journal_entries ({names}) VALUES ({placeholders})", columns
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def import_entries(self, entries: Iterable[dict], source: str = "mt5") -> int:
        count = 0
        for entry in entries:
            self.add(entry, source=source, external_id=entry.get("external_id"),
                     pnl=entry.get("pnl"))
            count += 1
        return count

    def query(self, symbol: str | None = None, session: str | None = None,
              setup: str | None = None, timeframe: str | None = None,
              executed: bool | None = None, limit: int = 0) -> list[dict]:
        where, params = [], []
        for column, value in (("symbol", symbol), ("session", session),
                              ("setup", setup), ("timeframe", timeframe)):
            if value:
                where.append(f"{column} = ?")
                params.append(value)
        if executed is not None:
            where.append("executed = ?")
            params.append(int(executed))
        sql = "SELECT payload FROM journal_entries"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY timestamp, id"
        if limit:
            sql += f" LIMIT {int(limit)}"
        rows = self._conn.execute(sql, params).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def all(self) -> list[dict]:
        return self.query()

    def count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0])

    def performance(self, **kwargs) -> dict:
        return performance(self.all(), **kwargs)
