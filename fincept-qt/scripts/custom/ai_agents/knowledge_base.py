"""Personal trading knowledge base: SQLite + FTS5.

Stores trades, SMC setups, past analyses, agent reports, backtest results,
mistakes and lessons, with provenance and a ranked full-text search.

    kb = KnowledgeBase()                 # in-memory (tests)
    kb = KnowledgeBase("path/kb.db")      # durable
    kb.add({"setup": "liquidity sweep", "session": "london", "r": 2.0})
    kb.add_research_report(decision, context)
    kb.query("liquidity london")

The legacy `add(dict)` / `query(text)` API is kept so existing callers work.
FTS5 is used when the SQLite build provides it; a LIKE fallback keeps the KB
usable otherwise. Embeddings stay optional - no external service is required.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_entries (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    source       TEXT,
    timestamp    TEXT,
    tags         TEXT,
    metadata     TEXT,
    payload      TEXT,
    content_hash TEXT UNIQUE,
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_knowledge_kind ON knowledge_entries(kind);
CREATE INDEX IF NOT EXISTS idx_knowledge_time ON knowledge_entries(timestamp);
"""

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
    title, body, content='knowledge_entries', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS knowledge_ai AFTER INSERT ON knowledge_entries BEGIN
    INSERT INTO knowledge_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
END;
CREATE TRIGGER IF NOT EXISTS knowledge_ad AFTER DELETE ON knowledge_entries BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, body)
    VALUES ('delete', old.id, old.title, old.body);
END;
CREATE TRIGGER IF NOT EXISTS knowledge_au AFTER UPDATE ON knowledge_entries BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, body)
    VALUES ('delete', old.id, old.title, old.body);
    INSERT INTO knowledge_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
END;
"""


def default_path() -> Path:
    import os
    root = os.environ.get("FINCEPT_DATA_DIR")
    if root:
        return Path(root) / "knowledge.db"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "com.fincept.terminal.community" / "knowledge.db"


def _tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9_]+", (text or "").lower())


class KnowledgeBase:
    def __init__(self, path: str | Path | None = None):
        self.path = str(path) if path else ":memory:"
        if path:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self.fts = True
        try:
            self._conn.executescript(_FTS_SCHEMA)
        except sqlite3.OperationalError:
            self.fts = False  # SQLite build without FTS5: LIKE fallback
        self._conn.commit()

    # ---- lifecycle ------------------------------------------------------
    def close(self) -> None:
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- writes ---------------------------------------------------------
    def add_document(self, kind: str, title: str, body: str, source: str = "",
                     timestamp: str = "", tags=None, metadata: dict | None = None,
                     payload: dict | None = None) -> int:
        title = title or (body[:80] if body else kind)
        digest = hashlib.sha256(
            "|".join([kind, title, body, source, timestamp]).encode("utf-8")).hexdigest()
        cursor = self._conn.execute(
            """INSERT OR IGNORE INTO knowledge_entries
               (kind, title, body, source, timestamp, tags, metadata, payload, content_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (kind, title, body, source, timestamp, json.dumps(tags or []),
             json.dumps(metadata or {}), json.dumps(payload or {}), digest))
        self._conn.commit()
        if cursor.lastrowid:
            return int(cursor.lastrowid)
        row = self._conn.execute("SELECT id FROM knowledge_entries WHERE content_hash = ?",
                                 (digest,)).fetchone()
        return int(row["id"]) if row else 0

    def add(self, entry: dict) -> int:
        """Legacy API: one journal-like dict."""
        title = str(entry.get("setup") or entry.get("title") or entry.get("symbol") or "note")
        return self.add_document(
            kind=str(entry.get("kind", "note")),
            title=title,
            body=" ".join(str(v) for v in entry.values() if v is not None),
            source=str(entry.get("source", "manual")),
            timestamp=str(entry.get("timestamp", "")),
            payload=entry,
        )

    def import_journal(self, entries) -> int:
        count = 0
        for entry in entries:
            kind = "trade" if entry.get("executed") else "setup"
            title = f"{entry.get('symbol', '?')} {entry.get('setup', '')} {entry.get('r_multiple', '')}".strip()
            body = json.dumps(entry, ensure_ascii=False)
            self.add_document(kind=kind, title=title, body=body,
                              source="journal", timestamp=str(entry.get("timestamp", "")),
                              tags=entry.get("tags"), metadata=entry, payload=entry)
            count += 1
        return count

    def add_research_report(self, decision: dict, context: dict | None = None) -> int:
        instrument = ((context or {}).get("instrument") or {}).get("symbol", "?")
        verdict = decision.get("engine_verdict", "REJECT")
        conclusion = decision.get("ai_conclusion", "WAIT")
        return self.add_document(
            kind="research",
            title=f"{instrument} SMC {verdict} -> {conclusion}",
            body=json.dumps({"decision": decision, "context_hash": (context or {}).get("context_hash")},
                            ensure_ascii=False),
            source="research_team",
            timestamp=str((context or {}).get("as_of", "")),
            metadata={"engine_verdict": verdict, "ai_conclusion": conclusion},
            payload=decision,
        )

    def add_lesson(self, lesson: str, source: str = "autopsy", metadata: dict | None = None) -> int:
        return self.add_document(kind="lesson", title=lesson[:80], body=lesson,
                                 source=source, metadata=metadata)

    def add_backtest(self, report: dict) -> int:
        symbol = report.get("symbol", "?")
        perf = report.get("performance") or {}
        return self.add_document(
            kind="backtest",
            title=f"{symbol} backtest trades={perf.get('trades', 0)}",
            body=json.dumps({k: report.get(k) for k in
                             ("symbol", "config", "performance", "segments_60_20_20",
                              "monte_carlo", "notes")}, ensure_ascii=False),
            source="smc_backtest_engine",
            timestamp=str(report.get("as_of", "")),
            metadata={"trades": perf.get("trades", 0), "total_r": perf.get("total_r")},
            payload=report,
        )

    # ---- reads ----------------------------------------------------------
    def _match_query(self, text: str) -> str:
        toks = _tokens(text)
        return " ".join(f'"{t}"' for t in toks)

    def query(self, q: str, top: int = 5, kind: str | None = None) -> list[dict]:
        match = self._match_query(q)
        if not match:
            return []
        if self.fts:
            sql = ("SELECT e.*, snippet(knowledge_fts, 1, '[', ']', '...', 8) AS snippet, "
                   "bm25(knowledge_fts) AS rank FROM knowledge_fts "
                   "JOIN knowledge_entries e ON e.id = knowledge_fts.rowid "
                   "WHERE knowledge_fts MATCH ?")
            params: list = [match]
            if kind:
                sql += " AND e.kind = ?"
                params.append(kind)
            sql += " ORDER BY rank LIMIT ?"
            params.append(int(top))
            try:
                rows = self._conn.execute(sql, params).fetchall()
            except sqlite3.OperationalError:
                rows = []
        else:
            like = f"%{q}%"
            sql = "SELECT * FROM knowledge_entries WHERE (title LIKE ? OR body LIKE ?)"
            params = [like, like]
            if kind:
                sql += " AND kind = ?"
                params.append(kind)
            sql += " LIMIT ?"
            params.append(int(top))
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row(row) for row in rows]

    def _row(self, row: sqlite3.Row) -> dict:
        data = dict(row)
        payload = json.loads(data.pop("payload") or "{}")
        out = {**payload,
               "id": data["id"], "kind": data["kind"], "title": data["title"],
               "body": data["body"], "source": data["source"],
               "timestamp": data["timestamp"],
               "snippet": data.get("snippet", data["body"][:160]),
               "score": -float(data["rank"]) if data.get("rank") is not None else 0.0}
        return out

    def get(self, entry_id: int) -> dict | None:
        row = self._conn.execute("SELECT * FROM knowledge_entries WHERE id = ?", (entry_id,)).fetchone()
        return self._row(row) if row else None

    def count(self, kind: str | None = None) -> int:
        if kind:
            return int(self._conn.execute("SELECT COUNT(*) FROM knowledge_entries WHERE kind = ?",
                                          (kind,)).fetchone()[0])
        return int(self._conn.execute("SELECT COUNT(*) FROM knowledge_entries").fetchone()[0])

    def stats(self) -> dict:
        rows = self._conn.execute(
            "SELECT kind, COUNT(*) AS n FROM knowledge_entries GROUP BY kind ORDER BY kind").fetchall()
        return {"total": self.count(), "fts": self.fts,
                "by_kind": {row["kind"]: row["n"] for row in rows}}
