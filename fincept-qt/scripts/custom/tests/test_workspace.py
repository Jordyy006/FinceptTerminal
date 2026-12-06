"""Research workspace: session lifecycle, persistence, rerun."""

import sys
import tempfile
from pathlib import Path

from _harness import run

from research_workspace import ResearchWorkspace


def test_lifecycle():
    ws = ResearchWorkspace()
    session = ws.start("Volatility 75 Index", "synthetic", ["H4", "M1"],
                       "2026-01-01T00:00:00Z", "hash123")
    assert session["status"] == "pending"
    assert session["timeframes"] == ["H4", "M1"]
    assert session["context_hash"] == "hash123"

    saved = ws.save(session["id"], {"engine_verdict": "CAUTION", "ai_conclusion": "WAIT"})
    assert saved["status"] == "completed"
    assert saved["result"]["ai_conclusion"] == "WAIT"
    assert ws.get("does-not-exist") is None


def test_cancel_and_rerun():
    ws = ResearchWorkspace()
    session = ws.start("EURUSD", "fx", ["M15"])
    cancelled = ws.cancel(session["id"])
    assert cancelled["status"] == "cancelled"

    rerun = ws.rerun(session["id"])
    assert rerun["id"] != session["id"]
    assert rerun["parent_id"] == session["id"]
    assert rerun["instrument"] == "EURUSD"
    assert rerun["status"] == "pending"
    assert ws.rerun("missing") is None


def test_list_and_status_filter():
    ws = ResearchWorkspace()
    a = ws.start("A")
    b = ws.start("B")
    ws.save(b["id"], {"x": 1})
    assert len(ws.list()) == 2
    assert [s["id"] for s in ws.list(status="completed")] == [b["id"]]
    assert ws.count() == 2


def test_persistence_across_reopen():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "research.db"
        with ResearchWorkspace(path) as ws:
            session = ws.start("V75", "synthetic", ["M1"])
            ws.save(session["id"], {"verdict": "CAUTION"})
        with ResearchWorkspace(path) as reopened:
            row = reopened.get(session["id"])
            assert row["result"]["verdict"] == "CAUTION"
            assert row["instrument"] == "V75"


def test_invalid_status_is_rejected():
    ws = ResearchWorkspace()
    session = ws.start("A")
    raised = False
    try:
        ws.save(session["id"], status="done-ish")
    except ValueError:
        raised = True
    assert raised


def test_cancel_stops_a_running_execution():
    import json

    from research_team import ResearchConfig
    from test_research_team import ctx, report

    ws = ResearchWorkspace()
    session = ws.start("V75")
    calls = []

    def llm(agent, messages):
        calls.append(agent)
        ws.cancel(session["id"])  # user clicks Cancel while the team runs
        return json.dumps(report(agent))

    row = ws.execute_session(session["id"], ctx(), llm, ResearchConfig())
    assert row["status"] == "cancelled"
    assert row["cancel_requested"] is True
    assert len(calls) == 1  # the next agent call saw the cancellation
    assert any(t.get("skipped") == "cancelled" for t in row["result"]["transcript"])


def test_execute_session_completes_and_persists_the_result():
    import json

    from research_team import ResearchConfig
    from test_research_team import ctx, report

    ws = ResearchWorkspace()
    session = ws.start("V75")
    row = ws.execute_session(
        session["id"], ctx(), lambda agent, messages: json.dumps(report(agent)),
        ResearchConfig(max_llm_calls=2))
    assert row["status"] == "completed"
    assert row["result"]["budget"]["calls"] == 2
    assert row["result"]["decision"]["engine_verdict"] == "CAUTION"


if __name__ == "__main__":
    sys.exit(run(globals()))
