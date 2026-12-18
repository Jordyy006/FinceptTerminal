#!/usr/bin/env python3
"""FQI-002-09 Lot B: fast negative control (random walks, fixed seeds).

On exact random walks no causal detector can beat costs. Criterion,
fixed before looking at outcomes:
  - per detector/benchmark, the mean net R POOLED over 2 seeds must stay
    within +2.5 standard errors of the mean (tolerance in SE units);
  - a cell may never reach PROMISING (bootstrap lb > 0) unless it is
    underpowered (accepted n < 100): below that size a positive bound
    cannot distinguish a leak from noise, so it is not a verdict.
The definitive version (10 seeds, both walk types, three spreads) is
tools/negative_control.py, run outside CI; this one is the quick gate.
Bootstrap here uses 500 draws (declared fast variant).
"""

from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
TOOLS = REPO / "scripts/custom/tools"
SMC = REPO / "scripts/custom/trading_engines/smc"
for p in (str(TOOLS), str(SMC)):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402

import calibration_eval as ce  # noqa: E402
import smc_experimental as x  # noqa: E402
import sync_bootstrap as sb  # noqa: E402
from smc import Candle  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(name)


T0 = datetime(2025, 7, 12, tzinfo=timezone.utc)
SEEDS = (42, 43)
BARS = 2600
POINT = 0.01
ce.BOOTSTRAP_DRAWS = 500


def to_candles(tf, minutes, rows):
    return [Candle("SIM", tf,
                   (T0 + timedelta(minutes=minutes * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   float(o), float(h), float(l), float(c))
            for i, (o, h, l, c) in enumerate(rows)]


def aggregate(rows, n):
    out = []
    for i in range(0, len(rows) - n + 1, n):
        s = rows[i:i + n]
        out.append((s[0][0], max(r[1] for r in s), min(r[2] for r in s), s[-1][3]))
    return out


def outcome_stats(trades):
    if not trades:
        return {"n": 0, "mean": 0.0, "se": None, "lb": None}
    rep = sb.replay_portfolio(trades)
    accepted = rep["accepted"]
    if not accepted:
        return {"n": 0, "mean": 0.0, "se": None, "lb": None}
    rs = np.array([t["net_r"] for t in accepted])
    boot = ce.bootstrap_lb(accepted)
    return {"n": len(rs), "mean": float(rs.mean()),
            "se": float(rs.std(ddof=1) / np.sqrt(len(rs))),
            "lb": boot["lb_alpha"] if boot else None}


pooled = {"H1": [], "H2": [], "H3": [], "TREND": [], "RANDOM": []}
per_cell = {"H1": [], "H2": [], "H3": [], "TREND": [], "RANDOM": []}
for seed in SEEDS:
    rng = np.random.default_rng(seed)
    prices = 1_000_000 + np.cumsum(rng.normal(0, 100.0, BARS * 15))
    rows = []
    for b in range(BARS):
        seg = prices[b * 15:(b * 15) + 16]
        rows.append((seg[0], seg.max(), seg.min(), seg[-1]))
    M15 = to_candles("M15", 15, rows)
    H1 = to_candles("H1", 60, aggregate(rows, 4))
    H4 = to_candles("H4", 240, aggregate(rows, 16))
    atr = x.atr_series(M15)
    atr_mean = float(np.mean([a for a in atr if a is not None]))
    spread_pts = int(round(0.02 * atr_mean / POINT))
    h1b, h4b = x.BiasLookup(H1, "H1"), x.BiasLookup(H4, "H4")
    funnel = {k: 0 for k in ("no_next_bar", "no_atr", "excluded_small_stop",
                             "excluded_cost_guard", "bad_geometry")}
    sig_map = {"H1": x.detect_h1(M15, h1b, h4b),
               "H2": x.detect_h2(M15, h1b),
               "H3": x.detect_h3(M15, h1b, h4b)}
    for det, sigs in sig_map.items():
        trades = [t for t in (ce.outcome_trade(M15, spread_pts, POINT, atr, s, funnel)
                              for s in sigs) if t]
        st = outcome_stats(trades)
        per_cell[det].append(st)
        pooled[det].extend(t["net_r"] for t in (sb.replay_portfolio(trades)["accepted"] if trades else []))
    trend = [t for t in (ce.benchmark_trade(M15, spread_pts, POINT, s["entry_index"],
                                           s["direction"], s["entry_price"],
                                           s["stop_price"])
                        for s in ce.trend_signals("SIM", H1, H4, M15)) if t]
    st = outcome_stats(trend)
    per_cell["TREND"].append(st)
    pooled["TREND"].extend(t["net_r"] for t in (sb.replay_portfolio(trend)["accepted"] if trend else []))
    rand = ce.random_benchmark(M15, atr, spread_pts, POINT,
                               np.random.default_rng(seed), 300)
    st = outcome_stats(rand)
    per_cell["RANDOM"].append(st)
    pooled["RANDOM"].extend(t["net_r"] for t in (sb.replay_portfolio(rand)["accepted"] if rand else []))

for name, rs in pooled.items():
    if not rs:
        check(f"{name} fast-control has trades", False)
        continue
    arr = np.array(rs)
    mean = float(arr.mean())
    se = float(arr.std(ddof=1) / np.sqrt(len(arr)))
    check(f"{name} pooled mean compatible with costs (<= +2.5 SE)",
          mean <= 2.5 * se, f"mean={mean:+.3f} se={se:.3f} n={len(arr)}")
    bad = [c for c in per_cell[name]
           if c["n"] >= 100 and c["lb"] is not None and c["lb"] > 0]
    check(f"{name} never PROMISING on a powered cell (n>=100)",
          not bad, f"cells={[(c['n'], round(c['lb'], 3)) for c in bad]}")

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
