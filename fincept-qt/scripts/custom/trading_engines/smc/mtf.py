"""Multi-timeframe confluence analyzer.

Combines per-timeframe SMC snapshots into a single bias + confirmation verdict.
Timeframes are ordered explicitly — sorting by string length would rank "H1"
below "M15", which silently picks the wrong confirmation timeframe.
"""

from __future__ import annotations

from typing import Sequence

from smc import Candle, analyze

TIMEFRAME_RANK = {
    "M1": 1, "M5": 2, "M15": 3, "M30": 4,
    "H1": 5, "H4": 6, "D1": 7, "W1": 8, "MN": 9,
}


def timeframe_rank(tf: str) -> tuple[int, str]:
    return (TIMEFRAME_RANK.get(tf.upper(), 99), tf.upper())


def bias_from_structure(snap: dict) -> str:
    """Derive a directional bias from the latest structure event."""
    events = snap.get("structure", [])
    if not events:
        return "neutral"
    last = events[-1]
    return "bullish" if last.direction == "bullish" else "bearish"


def analyze_mtf(candles_by_tf: dict[str, Sequence[Candle]]) -> dict:
    """Analyze multiple timeframes and return a confluence report.

    `candles_by_tf` maps timeframe label -> candle list (e.g. {"H1": [...], "M15": [...]}).
    The lowest timeframe (M1 < M5 < ... < H1) is the confirmation timeframe.
    """
    if not candles_by_tf:
        return {"bias": "neutral", "confirm": "none", "timeframes": {}, "verdict": "REJECT"}

    tf_order = sorted(candles_by_tf.keys(), key=timeframe_rank)
    confirm_tf = tf_order[0]

    per_tf = {}
    for tf in tf_order:
        snap = analyze(candles_by_tf[tf])
        liq = snap["liquidity"]
        per_tf[tf] = {
            "bias": bias_from_structure(snap),
            "structure": [e.kind for e in snap["structure"]],
            "session": snap["session"],
            "displacement": bool(snap["displacement"]),
            "liquidity": {
                "swept_high": liq["swept_high"],
                "swept_low": liq["swept_low"],
                "equal_highs": len(liq["equal_highs"]),
                "equal_lows": len(liq["equal_lows"]),
            },
        }

    biases = [per_tf[tf]["bias"] for tf in tf_order]
    bullish = biases.count("bullish")
    bearish = biases.count("bearish")

    if bullish > bearish:
        overall = "bullish"
    elif bearish > bullish:
        overall = "bearish"
    else:
        overall = "neutral"

    confirm = per_tf[confirm_tf]
    if overall == "neutral":
        verdict = "REJECT"
    elif confirm["bias"] == overall and confirm["displacement"]:
        verdict = "VALID"
    elif confirm["bias"] == overall:
        verdict = "CAUTION"
    else:
        verdict = "REJECT"

    return {
        "bias": overall,
        "confirm_timeframe": confirm_tf,
        "confirm_bias": confirm["bias"],
        "alignment": max(bullish, bearish) / len(tf_order),
        "timeframes": per_tf,
        "verdict": verdict,
    }
