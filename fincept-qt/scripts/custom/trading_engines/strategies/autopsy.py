"""Strategy Autopsy — diagnose why a strategy loses money."""

from __future__ import annotations


def autopsy(trades: list[dict]) -> dict:
    """trades: [{session, r, params, drawdown}]"""
    if not trades:
        return {"error": "no trades"}
    by_session = {}
    for t in trades:
        by_session.setdefault(t.get("session", "other"), []).append(t["r"])
    worst_session = min(by_session, key=lambda k: sum(by_session[k]) / len(by_session[k]))
    losing = [t for t in trades if t["r"] <= 0]
    over_opt = len({tuple(sorted(t.get("params", {}).items())) for t in trades}) < len(trades) / 2
    return {
        "total_r": sum(t["r"] for t in trades),
        "win_rate": 1 - len(losing) / len(trades),
        "worst_session": worst_session,
        "suspected_overfit": over_opt,
        "advice": "reduce parameters, avoid worst session, tighten stops",
    }