"""Knowledge base: legacy API, FTS5 search, persistence, imports."""

import sys
import tempfile
from pathlib import Path

from _harness import run

from knowledge_base import KnowledgeBase


def test_legacy_api_still_works():
    kb = KnowledgeBase()
    kb.add({"setup": "liquidity sweep", "session": "london", "r": 2.0})
    kb.add({"setup": "fvg retest", "session": "asia", "r": -1.0})
    hits = kb.query("liquidity london")
    assert hits and hits[0]["setup"] == "liquidity sweep"


def test_ranked_search_and_snippet():
    kb = KnowledgeBase()
    kb.add_document("trade", "EURUSD liquidity sweep", "London session swept the high then reversed")
    kb.add_document("trade", "GBPUSD fvg", "Asia retest of a fair value gap")
    hits = kb.query("liquidity london")
    assert hits[0]["title"] == "EURUSD liquidity sweep"
    assert hits[0]["source"] == ""
    if kb.fts:
        assert hits[0]["snippet"]


def test_deduplication():
    kb = KnowledgeBase()
    kb.add_document("note", "same", "body", source="manual", timestamp="2026-01-01")
    kb.add_document("note", "same", "body", source="manual", timestamp="2026-01-01")
    assert kb.count() == 1


def test_kind_filter():
    kb = KnowledgeBase()
    kb.add_document("trade", "EURUSD", "sweep")
    kb.add_document("lesson", "EURUSD", "sweep lesson")
    assert len(kb.query("EURUSD")) == 2
    assert [r["kind"] for r in kb.query("EURUSD", kind="lesson")] == ["lesson"]


def test_persistence_across_reopen():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "kb.db"
        with KnowledgeBase(path) as kb:
            kb.add_document("research", "V75", "confluence report", source="research_team")
        with KnowledgeBase(path) as reopened:
            assert reopened.count() == 1
            assert reopened.query("confluence")[0]["title"] == "V75"


def test_imports_from_journal_and_backtest():
    kb = KnowledgeBase()
    entries = [
        {"symbol": "EURUSD", "setup": "sweep", "r_multiple": 2.0, "executed": True,
         "timestamp": "2026-01-01T10:00:00Z"},
        {"symbol": "EURUSD", "setup": "fvg", "r_multiple": None, "executed": False,
         "timestamp": "2026-01-01T11:00:00Z"},
    ]
    assert kb.import_journal(entries) == 2
    assert kb.count("trade") == 1 and kb.count("setup") == 1

    decision = {"engine_verdict": "CAUTION", "ai_conclusion": "WAIT"}
    kb.add_research_report(decision, {"instrument": {"symbol": "V75"}, "as_of": "2026-01-01T12:00:00Z",
                                      "context_hash": "abc"})
    row = kb.query("CAUTION")[0]
    assert "V75" in row["title"] and "WAIT" in row["title"]

    kb.add_backtest({"symbol": "V75", "performance": {"trades": 3, "total_r": 1.5},
                     "config": {}, "notes": []})
    assert kb.count("backtest") == 1


def test_stats_and_empty_query():
    kb = KnowledgeBase()
    kb.add_document("note", "a", "b")
    stats = kb.stats()
    assert stats["total"] == 1
    assert stats["by_kind"] == {"note": 1}
    assert "fts" in stats
    assert kb.query("") == []
    assert kb.get(1)["title"] == "a"
    assert kb.get(999) is None


if __name__ == "__main__":
    sys.exit(run(globals()))
