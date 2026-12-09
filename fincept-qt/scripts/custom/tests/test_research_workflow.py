"""End-to-end CLI chain for the AI Research workflow (LLM calls stubbed).

context -> workspace start -> research-plan -> ten agent answers ->
research-evaluate -> workspace save -> workspace get

The only non-real link is the model call itself: LlmService is C++ and no
provider is reachable from this environment, so each agent answer is a
well-formed report produced locally. Everything else is the real CLI.
"""

import json
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

from _harness import ROOT, run
from test_market_context import END, frames

CLI = ROOT / "analyst.py"


def _call(args, payload=None):
    result = subprocess.run([sys.executable, str(CLI), *args],
                            input=json.dumps(payload) if payload is not None else None,
                            capture_output=True, text=True, timeout=300)
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        data = {"_raw": result.stdout[-500:], "_err": result.stderr[-500:]}
    return result.returncode, data


def _frames_payload():
    return {tf: [asdict(c) for c in rows] for tf, rows in frames().items()}


def _write(payload) -> str:
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(payload, tmp)
    tmp.close()
    return tmp.name


def _raw_report(agent: str) -> str:
    payload = {
        "agent": agent, "role": agent,
        "findings": ["structure observed on the shared context"],
        "evidence": [{"claim": "structure", "source": "context:snapshot", "timestamp": END}],
        "scenarios": {"bullish": [], "bearish": []},
        "invalidations": [], "confidence": "low", "insufficient_evidence": False,
        "case_kind": "unclassified",
    }
    if agent == "macro_analyst":
        payload["findings"] = ["NOT_APPLICABLE for a synthetic index"]
    elif agent == "quant_analyst":
        payload["findings"] = []
        payload["insufficient_evidence"] = True
    elif agent == "red_team":
        payload["findings"] = ["smc_analyst: the evidence is thin"]
    return json.dumps(payload)


def test_workspace_auto_category():
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "research.db")
        for instrument, expected in (("Volatility 75 Index", "synthetic"),
                                     ("EURUSD", "fx"), ("XAUUSD", "commodity")):
            code, session = _call(["workspace", "--action", "start", "--db", db,
                                   "--instrument", instrument, "--category", "auto"])
            assert code == 0, session
            assert session["category"] == expected, (instrument, session)


def test_workspace_payload_has_no_null_error():
    """Regression: session JSON must not carry `"error": null`.

    The AI Research screen treats a string "error" field as failure; a null
    error made every successful workspace start look like a Python error
    (`Python error at stage: workspace_start`) and left sessions pending.
    """
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "research.db")
        code, session = _call(["workspace", "--action", "start", "--db", db,
                               "--instrument", "EURUSD", "--category", "auto"])
        assert code == 0, session
        assert "error" not in session, session
        code, saved = _call(["workspace", "--action", "save", "--db", db,
                             "--session", session["id"], "--status", "completed"])
        assert code == 0, saved
        assert "error" not in saved, saved
        code, missing = _call(["workspace", "--action", "get", "--db", db,
                               "--session", "does-not-exist"])
        assert code == 0, missing
        assert missing.get("error") == "session not found", missing


def test_evaluate_envelope_and_llm_error_trace():
    """Host envelope meta is traced; bare {"error": ...} means llm_error."""
    code, context = _call(["context", "--data", "-", "--as-of", END,
                           "--category", "auto"], _frames_payload())
    assert code == 0, context
    context_path = _write(context)
    reports = {agent: _raw_report(agent) for agent in
               ("market_context", "news_analyst", "bull_researcher", "bear_researcher",
                "risk_analyst", "red_team", "synthesizer")}
    reports["quant_analyst"] = {"response": _raw_report("quant_analyst"),
                                "provider": "stub-provider", "model": "stub-model",
                                "retry_count": 1,
                                "requested_max_output_tokens": 9999,
                                "finish_reason": "stop", "request_id": "req-9",
                                "prompt_tokens": 100, "completion_tokens": 50,
                                "started_at": "2026-01-10T00:00:00Z",
                                "completed_at": "2026-01-10T00:00:01Z", "error": ""}
    reports["smc_analyst"] = {"error": "provider timeout"}
    reports["macro_analyst"] = {"response": "", "error": "provider HTTP 503",
                                "provider": "stub-provider", "model": "stub-model",
                                "retry_count": 2}
    reports_path = _write(reports)
    code, evaluated = _call(["research-evaluate", "--context", "@" + context_path,
                             "--reports", "@" + reports_path])
    assert code == 0, evaluated
    trace = {row["agent_id"]: row for row in evaluated["agent_trace"]}
    assert trace["smc_analyst"]["status"] == "llm_error", trace["smc_analyst"]
    assert trace["macro_analyst"]["status"] == "llm_error", trace["macro_analyst"]
    assert trace["macro_analyst"]["retry_count"] == 2
    assert trace["quant_analyst"]["status"] == "success", trace["quant_analyst"]
    assert trace["quant_analyst"]["provider"] == "stub-provider"
    assert trace["quant_analyst"]["retry_count"] == 1
    assert trace["quant_analyst"]["requested_max_output_tokens"] == 9999
    assert trace["quant_analyst"]["finish_reason"] == "stop"
    assert trace["quant_analyst"]["request_id"] == "req-9"
    decision = evaluated["decision"]
    assert "smc_analyst" in decision["failed_validation_agents"]
    assert decision["bull_case"], decision  # the stub bull report passed validation


def test_evaluate_reports_expose_diagnostics():
    """Every report carries a status; parse errors keep a bounded raw excerpt."""
    code, context = _call(["context", "--data", "-", "--as-of", END,
                           "--category", "auto"], _frames_payload())
    assert code == 0, context
    context_path = _write(context)
    wrong = json.loads(_raw_report("bear_researcher"))
    wrong["agent"] = "Bear Researcher"
    reports = {"market_context": "not json at all",
               "bull_researcher": _raw_report("bull_researcher"),
               "bear_researcher": json.dumps(wrong)}
    code, evaluated = _call(["research-evaluate", "--context", "@" + context_path,
                             "--reports", "@" + _write(reports)])
    assert code == 0, evaluated
    diag = evaluated["reports"]
    assert diag["market_context"]["status"] == "parse_error"
    assert "not json at all" in diag["market_context"]["raw_excerpt"]
    assert diag["bull_researcher"]["status"] == "success"
    assert diag["bull_researcher"]["ok"] is True
    assert diag["bear_researcher"]["status"] == "validation_failed"
    assert any("received 'Bear Researcher'" in e
               for e in diag["bear_researcher"]["errors"]), diag["bear_researcher"]
    assert evaluated["decision"]["engine_version"]


def test_workspace_history_filters_and_context_hash():
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "research.db")
        code, pending = _call(["workspace", "--action", "start", "--db", db,
                               "--instrument", "EURUSD", "--category", "auto",
                               "--context-hash", "hash123"])
        assert code == 0, pending
        assert pending["context_hash"] == "hash123"
        code, done = _call(["workspace", "--action", "start", "--db", db,
                            "--instrument", "XAUUSD", "--category", "auto"])
        assert code == 0, done
        code, saved = _call(["workspace", "--action", "save", "--db", db,
                             "--session", done["id"], "--status", "completed"])
        assert code == 0 and saved["status"] == "completed", saved
        code, listed = _call(["workspace", "--action", "list", "--db", db,
                              "--status", "pending"])
        assert code == 0, listed
        assert [s["id"] for s in listed["sessions"]] == [pending["id"]]
        code, everything = _call(["workspace", "--action", "list", "--db", db])
        assert {s["id"] for s in everything["sessions"]} == {pending["id"], done["id"]}


def test_research_plan_cli_with_prior():
    code, context = _call(["context", "--data", "-", "--as-of", END,
                           "--category", "auto"], _frames_payload())
    assert code == 0, context
    prior_path = _write({"bull_researcher": _raw_report("bull_researcher")})
    code, plan = _call(["research-plan", "--context", "@" + _write(context),
                        "--agent", "red_team", "--prior", "@" + prior_path])
    assert code == 0, plan
    assert [a["agent"] for a in plan["agents"]] == ["red_team"]
    joined = " ".join(m["content"] for m in plan["agents"][0]["messages"])
    assert "PRIOR AGENT REPORTS" in joined


def test_context_cli_refuses_explicit_mismatch():
    code, data = _call(["context", "--data", "-", "--instrument", "EURUSD",
                        "--category", "synthetic"], _frames_payload())
    assert code == 1
    assert "category mismatch" in data.get("error", ""), data


def test_full_research_chain():
    payload = _frames_payload()
    code, context = _call(["context", "--data", "-", "--as-of", END,
                           "--category", "auto"], payload)
    assert code == 0, context
    assert context["instrument"]["category"] == "synthetic"

    context_path = _write(context)
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "research.db")
        code, session = _call(["workspace", "--action", "start", "--db", db,
                               "--instrument", "Volatility 75 Index",
                               "--category", context["instrument"]["category"],
                               "--timeframes", "H4,H1,M15,M5,M1"])
        assert code == 0, session
        assert session["category"] == "synthetic"

        code, plan = _call(["research-plan", "--context", f"@{context_path}"])
        assert code == 0, plan
        assert len(plan["agents"]) == 10

        reports = {entry["agent"]: _raw_report(entry["agent"]) for entry in plan["agents"]}
        reports_path = _write(reports)
        code, evaluation = _call(["research-evaluate", "--context", f"@{context_path}",
                                  "--reports", f"@{reports_path}"])
        assert code == 0, evaluation
        assert evaluation["decision"]["engine_verdict"] == context["smc"]["mtf"]["verdict"]

        result_path = _write(evaluation)
        code, saved = _call(["workspace", "--action", "save", "--db", db,
                             "--session", session["id"], "--result", f"@{result_path}"])
        assert code == 0, saved
        assert saved["status"] == "completed"

        code, fetched = _call(["workspace", "--action", "get", "--db", db,
                               "--session", session["id"]])
        assert code == 0
        assert fetched["id"] == session["id"]
        decision = fetched["result"]["decision"]
        assert decision["ai_conclusion"] in ("WAIT", "NO_SETUP", "WATCH_OPPORTUNITY")
        assert decision["engine_version"]
        assert decision["debate_status"] in ("complete_debate", "partial_debate",
                                             "insufficient_context")
        # The ten traces survive the SQLite round-trip, metadata included.
        trace = {row["agent_id"]: row for row in decision["agent_trace"]}
        assert set(trace) == {entry["agent"] for entry in plan["agents"]}
        assert all("generation_status" in row for row in trace.values())


def test_not_applicable_agents_are_neither_errors_nor_missing():
    code, context = _call(["context", "--data", "-", "--as-of", END,
                           "--category", "auto"], _frames_payload())
    assert code == 0, context
    context_path = _write(context)
    payload = {
        "agent": "macro_analyst", "role": "Macro Analyst", "findings": [], "evidence": [],
        "scenarios": {"bullish": [], "bearish": []}, "invalidations": [],
        "confidence": "low", "insufficient_evidence": True, "host_generated": True,
        "note": "NOT_APPLICABLE: synthetic index - macro is not a directional factor",
    }
    reports = {"macro_analyst": {
        "response": json.dumps(payload), "provider": "", "model": "",
        "skipped": "not_applicable",
        "reason": "synthetic instrument: macro/news is not a directional input"}}
    code, evaluated = _call(["research-evaluate", "--context", "@" + context_path,
                             "--reports", "@" + _write(reports)])
    assert code == 0, evaluated
    trace = {row["agent_id"]: row for row in evaluated["agent_trace"]}
    macro = trace["macro_analyst"]
    assert macro["status"] == "not_applicable", macro
    assert macro["generation_status"] == "not_applicable", macro
    assert macro["validation_ok"] is True, macro
    assert "macro_analyst" not in evaluated["decision"]["failed_validation_agents"]
    assert "macro_analyst" not in evaluated["decision"]["agents_not_run"]


if __name__ == "__main__":
    sys.exit(run(globals()))
