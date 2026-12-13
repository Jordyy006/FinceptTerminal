"""Smoke tests for every custom module that does not need MT5 or the network.

Run:  python scripts/custom/tests/smoke.py

The live checks (MT5 terminal, BRVM/GDELT HTTP) are deliberately separate:
they depend on the user's machine and on third-party rate limits.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for sub in (
    "trading_engines/smc",
    "trading_engines/backtesting",
    "trading_engines/risk",
    "trading_engines/journal",
    "trading_engines/strategies",
    "data_providers",
    "data_providers/brvm",
    "data_providers/gdelt",
    "data_providers/mt5",
    "ai_agents",
    "integrations",
    "integrations/ntfy",
):
    p = str(ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

from advanced import grid_search, monte_carlo, walk_forward  # noqa: E402
from autopsy import autopsy  # noqa: E402
from brvm_provider import _find_table, _num  # noqa: E402
from journal import JournalEntry, r_multiple, stats  # noqa: E402
from knowledge_base import KnowledgeBase  # noqa: E402
from mt5_provider import _json_default  # noqa: E402
from orchestrator import run_team  # noqa: E402
from provider_manager import ProviderManager  # noqa: E402
from replay import Replayer  # noqa: E402
from risk import RiskLimits, check_limits, size_position  # noqa: E402
from smc import Candle, analyze  # noqa: E402
from mtf import analyze_mtf  # noqa: E402
from validator import validate  # noqa: E402


def mk(prices, tf="M1"):
    return [Candle("EURUSD", tf, f"2026-11-30T10:{i:02d}:00Z",
                   p, p + 0.0005, p - 0.0005, p + 0.0002)
            for i, p in enumerate(prices)]


def test_risk_sizing():
    res = size_position(10_000, 1.1000, 1.0950, RiskLimits(max_risk_pct=1.0),
                        tick_size=0.00001, tick_value=1.0)
    assert abs(res["risk_budget"] - 100.0) < 1e-9
    assert abs(res["volume"] - 0.2) < 1e-9


def test_risk_limits_reject_drawdown():
    res = check_limits({"equity": 10_000, "peak_equity": 12_000}, RiskLimits())
    assert res["ok"] is False
    assert "drawdown" in res["reason"]


def test_journal_r_and_stats():
    assert r_multiple(100, 95, 110, "buy") == 2.0
    assert r_multiple(100, 105, 90, "sell") == 2.0
    entries = [
        JournalEntry("EURUSD", "M15", "t1", "london", "sweep", "bullish",
                     r_multiple=2.0, executed=True),
        JournalEntry("EURUSD", "M15", "t2", "london", "sweep", "bullish",
                     r_multiple=-1.0, executed=True),
    ]
    s = stats(entries)
    assert s["trades"] == 2
    assert s["win_rate"] == 0.5
    assert s["total_r"] == 1.0


def test_backtest_advanced():
    folds = walk_forward([1, 2, 3, 4, 5], window=2)
    assert len(folds) == 3
    mc = monte_carlo([0.01, -0.005, 0.02], n_sims=50)
    assert mc["median_final"] > 0
    best = grid_search({"x": [1, 2, 3]}, lambda p: -abs(p["x"] - 2))
    assert best["params"] == {"x": 2}


def test_autopsy():
    res = autopsy([
        {"session": "london", "r": 2.0, "params": {"a": 1}},
        {"session": "asia", "r": -1.0, "params": {"a": 1}},
        {"session": "asia", "r": -0.5, "params": {"a": 2}},
    ])
    assert res["worst_session"] == "asia"
    assert res["win_rate"] > 0


def test_provider_manager_fallback():
    pm = ProviderManager()
    pm.register("primary", "Primary", fallback="backup")
    pm.register("backup", "Backup")
    pm.mark_error("primary", "quota")
    assert pm.primary_with_fallback("primary") == "backup"
    assert pm.get("backup").enabled


def test_knowledge_base_query():
    kb = KnowledgeBase()
    kb.add({"setup": "liquidity sweep", "session": "london", "r": 2.0})
    kb.add({"setup": "fvg retest", "session": "asia", "r": -1.0})
    hits = kb.query("liquidity london")
    assert hits and hits[0]["setup"] == "liquidity sweep"


def test_orchestrator_vetoes_missing_context():
    res = run_team({})
    assert res["verdict"] == "insufficient_evidence"
    assert set(res["red_team"]["missing"]) == {"smc", "stats", "macro", "risk"}

    full = {"smc": {"bias": "bullish", "verdict": "VALID"},
            "stats": {"trades": 10}, "macro": ["CPI"], "risk": {"ok": True}}
    assert run_team(full)["verdict"] == "VALID"


def test_brvm_number_and_table_parsing():
    assert _num("2 590") == 2590
    assert _num("1,57") == 1.57
    assert _num("-5,94") == -5.94
    assert _num("2 040 055 545 FCFA") == 2040055545
    table = [["Symbol", "Name", "Volume", "Previous price",
              "Opening price", "Closing price", "Change (%)"],
             ["ABJC", "SERVAIR", "1 449", "2 590", "2 585", "2 590", "1,57"]]
    assert _find_table([table], ("symbol", "closing price")) is table


def test_smc_snapshot_is_json_serializable():
    snap = analyze(mk([1.0, 1.1, 1.2, 1.15, 1.05, 1.25]))
    payload = json.dumps({"analysis": snap}, default=_json_default)
    parsed = json.loads(payload)["analysis"]
    assert "structure" in parsed and "order_blocks" in parsed
    assert isinstance(parsed["structure"], list)


def test_mtf_and_validator_agree_on_direction():
    candles = {"H1": mk([1.0, 1.1, 1.2, 1.1, 1.3], "H1"),
               "M15": mk([1.0, 1.1, 1.2, 1.1, 1.3], "M15")}
    mtf = analyze_mtf(candles)
    assert mtf["confirm_timeframe"] == "M15"
    snaps = {tf: analyze(c) for tf, c in candles.items()}
    verdict = validate(candles, snaps, {"require": {}})
    assert verdict["status"] in ("VALID", "CAUTION", "REJECT")
    assert verdict["confirm_timeframe"] == "M15"


def test_replay_never_exposes_future():
    candles = mk([1.0, 1.1, 1.2, 1.3])
    r = Replayer(candles, start=1)
    seen = r.visible()
    assert seen[-1] is candles[1]
    assert len(seen) == 2


def test_integrations_import():
    import intel  # noqa: F401
    import n8n  # noqa: F401
    import notify  # noqa: F401
    import mcp_bridge  # noqa: F401
    assert callable(intel.west_africa)
    assert callable(n8n.trigger)
    assert callable(notify.send)
    assert callable(mcp_bridge.call)


def test_analyst_cli_entry_point():
    """The terminal's `python` MCP tool runs scripts via their __main__ block."""
    import subprocess
    cli = ROOT / "analyst.py"
    assert "__main__" in cli.read_text(encoding="utf-8")
    out = subprocess.run([sys.executable, str(cli), "risk-size", "--equity", "10000",
                          "--entry", "1.1", "--stop", "1.095",
                          "--tick-size", "0.00001", "--tick-value", "1.0"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    payload = json.loads(out.stdout)
    assert abs(payload["risk_budget"] - 100.0) < 1e-9
    listed = subprocess.run([sys.executable, str(cli), "list"],
                            capture_output=True, text=True, timeout=60)
    assert set(json.loads(listed.stdout)["commands"]) >= {"risk-size", "journal-stats", "orchestrate"}


def main() -> int:
    failures = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as exc:
                failures += 1
                print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    if failures:
        print(f"{failures} test(s) failed")
        return 1
    print("all smoke tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
