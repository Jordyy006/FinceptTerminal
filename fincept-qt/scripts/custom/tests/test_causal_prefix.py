#!/usr/bin/env python3
"""FQI-002-09 Lot B: causality (prefix-stability) test per detector.

A signal confirmed at bar t must be identical whether it is computed on
candles[:t+1] or on the full series restricted to index t. Any
difference means future bars influenced a past decision (look-ahead).

Covered: H1, H2, H3 (smc_experimental) and the trend benchmark
(calibration_eval.trend_signals). HTF series are truncated to the bars
already closed at the cut instant, so the test is strict about the
whole decision chain, not just the M15 slice.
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
from smc import Candle, parse_timestamp  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


T0 = datetime(2025, 7, 12, tzinfo=timezone.utc)


def sim(bars, seed=7, step=100.0):
    rng = np.random.default_rng(seed)
    prices = 1_000_000 + np.cumsum(rng.normal(0, step, bars * 3))
    rows = []
    for b in range(bars):
        seg = prices[b * 3:(b * 3) + 4]
        rows.append((seg[0], seg.max(), seg.min(), seg[-1]))
    return rows


def to_candles(rows, tf, minutes):
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        ts = (T0 + timedelta(minutes=minutes * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(Candle("SIM", tf, ts, float(o), float(h), float(l), float(c)))
    return out


def aggregate(rows, n):
    out = []
    for i in range(0, len(rows) - n + 1, n):
        s = rows[i:i + n]
        out.append((s[0][0], max(r[1] for r in s), min(r[2] for r in s), s[-1][3]))
    return out


M15_ROWS = sim(700)
M15 = to_candles(M15_ROWS, "M15", 15)
H1 = to_candles(aggregate(M15_ROWS, 4), "H1", 60)
H4 = to_candles(aggregate(M15_ROWS, 16), "H4", 240)


def htf_upto(candles, ts, minutes):
    out = []
    for c in candles:
        if parse_timestamp(c.timestamp) + timedelta(minutes=minutes) <= ts:
            out.append(c)
    return out


def sig_key(s):
    return (s.signal_index, s.direction, round(s.stop_level, 6), s.object_id)


def stable(detector, t):
    cut_ts = parse_timestamp(M15[t].timestamp) + timedelta(minutes=15)
    h1 = htf_upto(H1, cut_ts, 60)
    h4 = htf_upto(H4, cut_ts, 240)
    if len(h1) < 20 or len(h4) < 5:
        return True  # not enough HTF context: nothing decidable yet
    h1b, h4b = x.BiasLookup(h1, "H1"), x.BiasLookup(h4, "H4")
    if detector == "H1":
        full = x.detect_h1(M15, h1b, h4b)
        trunc = x.detect_h1(M15[:t + 1], h1b, h4b)
    elif detector == "H2":
        full = x.detect_h2(M15, h1b)
        trunc = x.detect_h2(M15[:t + 1], h1b)
    else:
        full = x.detect_h3(M15, h1b, h4b)
        trunc = x.detect_h3(M15[:t + 1], h1b, h4b)
    a = {sig_key(s) for s in full if s.signal_index <= t}
    b = {sig_key(s) for s in trunc}
    return a == b


for t in (120, 300, 500, 650):
    check(f"H1 prefix-stable at t={t}", stable("H1", t))
    check(f"H2 prefix-stable at t={t}", stable("H2", t))
    check(f"H3 prefix-stable at t={t}", stable("H3", t))

# Trend benchmark: signals with entry_index-1 <= t must match on truncation.
for t in (120, 300, 500, 650):
    cut_ts = parse_timestamp(M15[t].timestamp) + timedelta(minutes=15)
    h1 = htf_upto(H1, cut_ts, 60)
    h4 = htf_upto(H4, cut_ts, 240)
    full = ce.trend_signals("SIM", H1, H4, M15)
    trunc = ce.trend_signals("SIM", h1, h4, M15[:t + 1])
    a = {(s["signal_index"], s["direction"], s["object_id"]) for s in full
         if s["signal_index"] <= t}
    b = {(s["signal_index"], s["direction"], s["object_id"]) for s in trunc}
    check(f"TREND prefix-stable at t={t}", a == b)

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
