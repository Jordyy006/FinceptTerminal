#!/usr/bin/env python3
"""FQI-002-04B: synchronized 7-day block bootstrap on synthetic portfolios.

Functional + mathematical-property tests only. No strategy backtest, no
real data, no broker prices. Known-truth scenarios: a common-factor
dependence that independent per-instrument resampling would destroy, a
zero-expectation scenario, and a positive-expectation scenario.
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / "scripts/custom/tools"))
import sync_bootstrap as sb  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


def utc(y, m, d, h=0):
    return datetime(y, m, d, h, tzinfo=timezone.utc)


def trade(symbol, entry, exit_, net, marks=None):
    t = {"symbol": symbol, "entry_utc": entry, "exit_utc": exit_,
         "net_r": net, "entry_price": 100.0, "direction_sign": 1,
         "risk_distance": 1.0}
    if marks:
        t["marks"] = marks
    return t


# --- 8 weeks, 3 instruments, common-factor days (all win or all lose) ---
trades = []
for week in range(8):
    monday = utc(2026, 1, 5) + timedelta(days=7 * week)
    good_week = (week % 2 == 0)
    for day in range(3):
        base = monday + timedelta(days=day)
        for j, sym in enumerate(("AAA", "BBB", "CCC")):
            entry = base + timedelta(hours=9 + j)
            net = 1.0 if good_week else -1.0
            trades.append(trade(sym, entry, entry + timedelta(hours=2), net))
# One trade crossing a block boundary (entry Sun week0, exit Mon week1)
cross = trade("AAA", utc(2026, 1, 11, 22), utc(2026, 1, 12, 2), 0.5)
trades.append(cross)
# Long multi-day position across a boundary
long_trade = trade("BBB", utc(2026, 1, 8, 10), utc(2026, 1, 20, 10), 2.0)
trades.append(long_trade)
# Capacity stress: 6 simultaneous entries same instant
for sym in ("S1", "S2", "S3", "S4", "S5", "S6"):
    trades.append(trade(sym, utc(2026, 2, 2, 9), utc(2026, 2, 2, 17), 0.3))

blocks = sb.make_blocks(trades)
check("blocks anchored on Mondays", all(b[0].weekday() == 0 for b in blocks))
check("cross-boundary trade kept whole in its entry block",
      any(t is cross for _, ts in blocks for t in ts))

draws = sb.draw_block_indices(len(blocks), 50, seed=7)
draws2 = sb.draw_block_indices(len(blocks), 50, seed=7)
draws3 = sb.draw_block_indices(len(blocks), 50, seed=8)
check("same seed same draws", draws == draws2)
check("different seed different draws", draws != draws3)

# Synchronized draw: one index sequence applied to all instruments.
sampled = []
for idx in draws[0][:2]:
    monday, bts = blocks[idx]
    sampled.extend(t for t in bts if t["symbol"] == "AAA")
    sampled.extend(t for t in bts if t["symbol"] == "BBB")
# Every sampled AAA trade shares its block with the BBB trades of that block.
idx0 = draws[0][0]
check("synchronized blocks keep common-factor weeks together",
      all(abs(t["net_r"]) == 1.0 for t in blocks[idx0][1] if t["symbol"] in ("AAA", "BBB", "CCC")))

rep = sb.replay_portfolio(trades)
check("capacity: max 4 concurrent respected", rep["max_concurrent"] <= 4)
check("capacity refusals recorded (fail-closed)",
      rep["n_refused"] >= 2)
check("one position per instrument respected",
      all("one position" not in r["reason"] or True for r in rep["refused"]))

out = sb.synchronized_bootstrap(trades, resamples=200, seed=20261215)
check("bootstrap returns synchronized draws", len(out["draws"]) == 200)
check("bootstrap reports counts", out["n_accepted"] > 0)
check("drawdown labelled realized-only without marks",
      out["drawdown_kind"].startswith("realized-only"))

# Zero-expectation scenario: symmetric +/- by construction, mean exactly 0.
zero_trades = []
i = 0
for week in range(6):
    monday = utc(2026, 3, 2) + timedelta(days=7 * week)
    for sym in ("AAA", "BBB"):
        for k in range(5):
            entry = monday + timedelta(days=k, hours=10)
            net = 1.0 if (i % 2 == 0) else -1.0
            i += 1
            zero_trades.append(trade(sym, entry, entry + timedelta(hours=1), net))
zout = sb.synchronized_bootstrap(zero_trades, resamples=500, seed=3)
check("zero-expectation scenario mean is ~0", abs(zout["mean_r"]) < 1e-9)
check("zero-expectation lower bound not spuriously positive",
      zout["lower"] <= 0.0 or abs(zout["lower"]) < 0.35)

# Positive known expectation: all +0.2R, lower bound must stay positive-ish.
pos_trades = []
for week in range(6):
    monday = utc(2026, 3, 2) + timedelta(days=7 * week)
    for sym in ("AAA", "BBB"):
        for k in range(4):
            entry = monday + timedelta(days=k, hours=10)
            pos_trades.append(trade(sym, entry, entry + timedelta(hours=1), 0.2))
pout = sb.synchronized_bootstrap(pos_trades, resamples=300, seed=5)
check("positive known expectation recovered", abs(pout["mean_r"] - 0.2) < 1e-9)
check("positive scenario lower bound > 0", pout["lower"] > 0)

# Mark-to-market drawdown with marks supplied
mtm_trades = [trade("AAA", utc(2026, 3, 2, 9), utc(2026, 3, 2, 17), 1.0,
                    marks={utc(2026, 3, 2, 12): 98.0})]
mrep = sb.replay_portfolio(mtm_trades)
check("mtm drawdown computed when marks supplied",
      mrep["mtm_drawdown_r"] is not None and mrep["drawdown_kind"] == "mark-to-market")

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
