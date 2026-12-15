#!/usr/bin/env python3
"""Synchronized calendar-block bootstrap for multi-instrument portfolios.

Blocks are fixed UTC calendar weeks (Monday 00:00 UTC anchor, 7 days).
One draw sequence is shared by every instrument, preserving cross-
instrument dependence, intra-block autocorrelation, simultaneous events
and trades crossing block boundaries (a trade is assigned to the block
of its entry; its exit may lie in a later block and is never truncated).

Portfolio replay is event-time merged with PRE-FNCPT-002 simulation
constraints (0.25% risk/trade, max 4 concurrent, max 1% concurrent,
one position per instrument) and rejects entries fail-closed.
Drawdown over close events is labelled realized-only; a mark-to-market
variant is computed when the synthetic scenario supplies price marks.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

RISK_PCT = 0.0025
MAX_POSITIONS = 4
MAX_CONCURRENT_RISK = 0.01


def block_start(dt: datetime) -> datetime:
    d = dt.astimezone(timezone.utc).date()
    monday = d - timedelta(days=d.weekday())
    return datetime(monday.year, monday.month, monday.day, tzinfo=timezone.utc)


def make_blocks(trades, anchor_start=None):
    """Group trades by entry block; anchor defaults to earliest entry block."""
    starts = [block_start(t["entry_utc"]) for t in trades]
    if not starts:
        return []
    lo = block_start(anchor_start) if anchor_start else min(starts)
    hi = max(starts)
    blocks, cursor = [], lo
    by_start = {}
    for t in trades:
        by_start.setdefault(block_start(t["entry_utc"]), []).append(t)
    while cursor <= hi:
        blocks.append((cursor, list(by_start.get(cursor, []))))
        cursor += timedelta(days=7)
    return blocks


def draw_block_indices(n_blocks, resamples, seed):
    rng = np.random.default_rng(seed)
    if n_blocks == 0:
        return []
    return [list(map(int, rng.integers(0, n_blocks, size=n_blocks)))
            for _ in range(resamples)]


def replay_portfolio(trades):
    """Event-time replay. trades: entry_utc/exit_utc/symbol/net_r (+optional marks).

    Entries are processed in (time, symbol) order; exits before entries at
    the same instant. Capacity breaches are rejected (counted), never
    selected by future performance. Returns dict with accepted/rejected,
    realized drawdown curve (close events) and optional mark-to-market DD.
    """
    events = []
    for t in trades:
        events.append((t["exit_utc"], 0, t["symbol"], "exit", t))
        events.append((t["entry_utc"], 1, t["symbol"], "entry", t))
    events.sort(key=lambda e: (e[0], e[1], e[2]))
    open_by_symbol, open_risk = {}, 0.0
    accepted, refused = [], []
    equity_r, peak, realized_dd = 0.0, 0.0, 0.0
    max_concurrent = 0
    marks = []  # (utc, cumulative unrealized R of open positions at marks) if supplied

    def _mtm_drawdown_now(ts):
        total = equity_r
        for sym, t in open_by_symbol.items():
            m = t.get("marks", {})
            price = m.get(ts)
            if price is None:
                continue
            total += (price - t["entry_price"]) * t["direction_sign"] \
                / t["risk_distance"]
        return total

    for ts, _kind, symbol, typ, t in events:
        if typ == "exit":
            if symbol in open_by_symbol and open_by_symbol[symbol] is t:
                del open_by_symbol[symbol]
                open_risk -= RISK_PCT
                equity_r += t["net_r"]
                peak = max(peak, equity_r)
                realized_dd = min(realized_dd, equity_r - peak)
            continue
        # entry
        if symbol in open_by_symbol:
            refused.append({"trade": t, "reason": "one position per instrument"})
            continue
        if len(open_by_symbol) >= MAX_POSITIONS:
            refused.append({"trade": t, "reason": "max concurrent positions"})
            continue
        if open_risk + RISK_PCT > MAX_CONCURRENT_RISK + 1e-12:
            refused.append({"trade": t, "reason": "max concurrent risk"})
            continue
        open_by_symbol[symbol] = t
        open_risk += RISK_PCT
        accepted.append(t)
        max_concurrent = max(max_concurrent, len(open_by_symbol))
        if t.get("marks"):
            marks.append((ts, _mtm_drawdown_now(ts)))
    mtm_dd = None
    if marks:
        running_peak, worst = 0.0, 0.0
        for _ts, val in marks:
            running_peak = max(running_peak, val)
            worst = min(worst, val - running_peak)
        mtm_dd = worst
    return {
        "accepted": accepted, "refused": refused,
        "mean_r": float(np.mean([t["net_r"] for t in accepted])) if accepted else 0.0,
        "realized_drawdown_r": realized_dd,
        "mtm_drawdown_r": mtm_dd,
        "drawdown_kind": "mark-to-market" if mtm_dd is not None else "realized-only",
        "max_concurrent": max_concurrent,
        "n_accepted": len(accepted), "n_refused": len(refused),
    }


def synchronized_bootstrap(trades, resamples=10000, seed=20261215):
    blocks = make_blocks(trades)
    draws = draw_block_indices(len(blocks), resamples, seed)
    means, realized_dds, accepted_counts, refused_counts = [], [], [], []
    max_conc = 0
    for draw in draws:
        sampled = []
        for idx in draw:
            sampled.extend(blocks[idx][1])
        rep = replay_portfolio(sampled)
        means.append(rep["mean_r"])
        realized_dds.append(rep["realized_drawdown_r"])
        accepted_counts.append(rep["n_accepted"])
        refused_counts.append(rep["n_refused"])
        max_conc = max(max_conc, rep["max_concurrent"])
    if not means:
        return {"n_blocks": 0, "mean_r": 0.0, "lower": 0.0, "upper": 0.0,
                "drawdown_r": 0.0, "drawdown_kind": "realized-only",
                "n_accepted": 0, "n_refused": 0, "max_concurrent": 0}
    arr = np.array(means)
    return {
        "n_blocks": len(blocks),
        "mean_r": float(np.mean([t["net_r"] for t in trades])),
        "lower": float(np.percentile(arr, 2.5)),
        "upper": float(np.percentile(arr, 97.5)),
        "drawdown_r": float(np.percentile(realized_dds, 95)),
        "drawdown_kind": "realized-only (close events; no marks supplied)",
        "n_accepted": int(np.mean(accepted_counts)) if accepted_counts else 0,
        "n_refused": int(np.mean(refused_counts)) if refused_counts else 0,
        "max_concurrent": max_conc,
        "draws": draws,
    }
