#!/usr/bin/env python3
"""The single validation read (PRE-FNCPT-001).

One run, after the decider's written instruction. It refuses to open any
validation file without the unlock token. stdout is the verbatim record; the
JSON report is written next to it.

Exit codes: 0 = read executed (whatever the verdict), 2 = precondition,
3 = execution error. The verdict lives in the JSON, never in the exit code.

    python run_validation.py --out validation_read_20261213T...json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from path_guard import require_validation_unlock
from research_stats import summary
from trade_pipeline import CONVENTION, load_costs, rule_trades

SNAPSHOT = Path(r"C:\Users\Jordy\Documents\Production_Claude\SMC-LONG-HISTORY")
EXPORTS = SNAPSHOT / "candles"
SPECS = SNAPSHOT / "account_and_instrument_specs.json"
MEDIANS = SNAPSHOT / "median_spreads.json"
FAMILIES = SNAPSHOT / "instrument_families.json"
VALIDATION_START = datetime(2026, 6, 13, 10, 7, 30, tzinfo=timezone.utc)
VALIDATION_END = datetime(2026, 12, 12, 9, 45, tzinfo=timezone.utc)
HOLD = CONVENTION["hold"]
MIN_INDEX = CONVENTION["min_index"]
RISK_PCT = 0.0025                       # protocol section 9 (study risk)
DRAWDOWN_LIMIT_R = 0.10 / RISK_PCT      # 10% of capital at 0.25% risk = 40R


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def load_rows(symbol: str) -> list[dict]:
    path = EXPORTS / f"{symbol.replace(' ', '_').replace('/', '_')}_M15.csv"
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        s, tf, ts, o, h, l, c, _vol, spread, _rv = line.split(",")
        rows.append({"timestamp": ts, "open": float(o), "high": float(h),
                     "low": float(l), "close": float(c), "spread": float(spread)})
    return rows


def crosses_rollover(rows: list[dict], entry: int) -> bool:
    """True when the 20-bar hold spans a UTC midnight (swap applies)."""
    if entry + HOLD >= len(rows):
        return False
    a = utc(rows[entry]["timestamp"]).date()
    b = utc(rows[entry + HOLD]["timestamp"]).date()
    return a != b


def collect(family: str, symbols: list[str]) -> tuple[list[dict], dict]:
    from smc import Candle
    trades, series = [], {}
    for symbol in symbols:
        rows = [r for r in load_rows(symbol)
                if VALIDATION_START <= utc(r["timestamp"]) <= VALIDATION_END]
        if len(rows) < MIN_INDEX + HOLD + 2:
            continue
        candles = [Candle(symbol, "M15", r["timestamp"], r["open"], r["high"],
                          r["low"], r["close"]) for r in rows]
        costs = load_costs(SPECS, symbol, MEDIANS)
        found = rule_trades(candles,
                            costs={"spread": costs["spread"],
                                   "slippage_side": costs["spread"]})
        series[symbol] = rows
        for trade in found:
            net = trade["net_r"]
            if crosses_rollover(rows, trade["entry_index"]):
                swap_points = costs["swap_long"] if trade["direction"] == "bullish" \
                    else costs["swap_short"]
                net -= abs(swap_points) * costs["point"] / trade["risk_distance"]
            trades.append({"symbol": symbol, "risk": trade["risk_distance"],
                           "direction": trade["direction"], "net_r": net})
    return trades, series


def random_null(trades: list[dict], series: dict, simulations: int = CONVENTION["simulations"],
                seed: int = CONVENTION["seed"]) -> list[float]:
    """Random entry times, same count, geometry, instrument and costs."""
    if not trades:
        return []
    symbols = sorted(series)
    base, length, open_all, high_all, low_all, close_all = {}, {}, [], [], [], []
    offset = 0
    for symbol in symbols:
        rows = series[symbol]
        base[symbol] = offset
        length[symbol] = len(rows)
        open_all.extend(r["open"] for r in rows)
        high_all.extend(r["high"] for r in rows)
        low_all.extend(r["low"] for r in rows)
        close_all.extend(r["close"] for r in rows)
        offset += len(rows)
    open_all, high_all = np.array(open_all), np.array(high_all)
    low_all, close_all = np.array(low_all), np.array(close_all)
    inst = np.array([symbols.index(t["symbol"]) for t in trades])
    bases = np.array([base[s] for s in symbols])
    lengths = np.array([length[s] for s in symbols])
    risks = np.array([t["risk"] for t in trades])
    longs = np.array([t["direction"] == "bullish" for t in trades])
    lows = bases[inst] + MIN_INDEX
    highs = bases[inst] + lengths[inst] - HOLD - 2
    offsets = np.arange(1, HOLD + 1)
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(simulations):
        j = rng.integers(lows, highs)
        absolute = bases[inst] + j
        index = absolute[:, None] + offsets[None, :]
        entry = close_all[absolute]
        stop = np.where(longs, entry - risks, entry + risks)
        target = np.where(longs, entry + 2 * risks, entry - 2 * risks)
        gap = np.where(longs[:, None], open_all[index] <= stop[:, None],
                       open_all[index] >= stop[:, None])
        stop_hit = np.where(longs[:, None], low_all[index] <= stop[:, None],
                            high_all[index] >= stop[:, None])
        target_hit = np.where(longs[:, None], high_all[index] >= target[:, None],
                              low_all[index] <= target[:, None])
        first_stop = np.where(stop_hit.any(axis=1), stop_hit.argmax(axis=1), HOLD)
        first_target = np.where(target_hit.any(axis=1), target_hit.argmax(axis=1), HOLD)
        first_gap = np.where(gap.any(axis=1), gap.argmax(axis=1), HOLD)
        result = np.where(longs, close_all[absolute + HOLD] - entry,
                          entry - close_all[absolute + HOLD]) / risks
        result = np.where(first_target < first_stop, 2.0, result)
        result = np.where((first_stop <= first_target) & (first_stop < HOLD), -1.0, result)
        bounded_gap = np.minimum(first_gap, HOLD - 1)
        gap_open = open_all[index][np.arange(len(j)), bounded_gap]
        result = np.where(first_gap < HOLD,
                          np.where(longs, gap_open - entry, entry - gap_open) / risks,
                          result)
        means.append(float(result.mean()))
    return means


def decide(family: str, trades: list[dict], series: dict) -> dict:
    returns = [t["net_r"] for t in trades]
    null = random_null(trades, series)
    row = summary(returns, null, drawdown_limit_r=DRAWDOWN_LIMIT_R)
    row["family"] = family
    row["status"] = row.get("status", "REJECT_POWER")
    return row


def _selftest() -> int:
    failures = 0

    def check(name, ok, detail=""):
        nonlocal failures
        print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail and not ok else ""))
        failures += 0 if ok else 1

    prices = [100 + (i % 5) * 2 - (i % 7) for i in range(120)]
    series = {"A": [{"timestamp": f"2026-07-01T10:{i:02d}:00Z", "open": p, "high": p + 1,
                     "low": p - 1, "close": p} for i, p in enumerate(prices)]}
    trades = [{"symbol": "A", "risk": 1.0, "direction": "bullish", "net_r": 0.5} for _ in range(5)]
    first = random_null(trades, series, simulations=20, seed=3)
    second = random_null(trades, series, simulations=20, seed=3)
    other = random_null(trades, series, simulations=20, seed=4)
    check("null has one value per simulation", len(first) == 20)
    check("null is deterministic with one seed", first == second)
    check("another seed changes the null", first != other)
    check("no trades gives an empty null", random_null([], series) == [])
    empty = decide("synthetic", [], {})
    check("no trades -> REJECT_POWER", empty["status"] == "REJECT_POWER", empty)
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--unlock", default="VALIDATION_UNLOCKED")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()

    try:
        require_validation_unlock(args.unlock)  # before any validation file is opened
    except PermissionError as exc:
        print(json.dumps({"status": "LOCKED", "reason": str(exc)}))
        return 2
    try:
        families = json.loads(FAMILIES.read_text(encoding="utf-8"))["families"]
        report = {"read_utc": datetime.now(timezone.utc).isoformat(),
                  "validation_start_utc": VALIDATION_START.isoformat(),
                  "validation_end_utc": VALIDATION_END.isoformat(),
                  "risk_pct": RISK_PCT, "drawdown_limit_r": DRAWDOWN_LIMIT_R,
                  "convention": CONVENTION, "families": {}}
        for family, symbols in families.items():
            trades, series = collect(family, symbols)
            report["families"][family] = decide(family, trades, series)
        statuses = [row["status"] for row in report["families"].values()]
        report["overall_status"] = ("EDGE" if "EDGE" in statuses
                                    else "REJECT_POWER" if "REJECT_POWER" in statuses
                                    else "NO_EDGE")
        out = args.out or (Path.cwd() / "validation_read.json")
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"overall_status": report["overall_status"],
                          "families": {k: {"status": v["status"], "trades": v["trades"],
                                           "mean_r": v.get("mean_r"),
                                           "lower_bound_1malpha": v.get("lower_bound_1malpha"),
                                           "noise_p95": v.get("noise_p95")}
                                       for k, v in report["families"].items()},
                          "report": str(out)}))
        return 0
    except Exception as exc:  # the verdict never hides an execution error
        print(json.dumps({"status": "ERROR", "error": f"{type(exc).__name__}: {exc}"}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
