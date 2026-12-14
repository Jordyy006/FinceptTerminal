#!/usr/bin/env python3
"""The single validation read (PRE-FNCPT-001).

One run, after the decider's written instruction. It refuses to open any
validation file without the unlock token. stdout is the verbatim record; the
JSON report is written next to it.

Exit codes: 0 = read executed (whatever the verdict), 2 = precondition,
3 = execution error. The verdict lives in the JSON, never in the exit code.

    python run_validation.py --out validation_read_20261213.json

Runner conventions (declared here and in HARNESS_PIN.json before the read):
- Detection runs on the FULL series (same method as the calibration golden);
  trades are kept only when the entry timestamp is inside the validation
  window, the full-series entry index is >= min_index, and the full 20-bar
  hold stays inside the data (protocol sections 3-4).
- Costs (protocol section 5): median spread round trip + 1x median spread
  slippage per side (median looked up by exact, then underscore-normalized
  name, converted points x point to price units); signed terminal swap once
  per UTC date change
  spanned by the hold (credit/debit as stored).
- Noise reference (protocol section 7): 5000 simulations,
  numpy.random.default_rng (PCG64), seed 20261212, random entries in the
  same validation window with the same stop/target/hold AND the same costs
  (spread, slippage, signed swap on rollover).
- Intra-bar precedence mirrors research_stats.trade_outcome exactly:
  gap at the open, then stop, then target, bar by bar.
- Overall status (protocol section 8 defines per-test criteria only, so the
  runner declares): EDGE only when BOTH primary families are EDGE;
  REJECT_POWER when any family is REJECT_POWER; otherwise NO_EDGE.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[4]
_ENGINE_DIR = _ROOT / "pinned_engine"
if not _ENGINE_DIR.is_dir():
    _ENGINE_DIR = _ROOT / "fincept-qt" / "scripts" / "custom" / "trading_engines" / "smc"
for _p in (_ENGINE_DIR,
           _ROOT / "fincept-qt" / "scripts" / "custom" / "tools",
           _ROOT / "fincept-qt" / "scripts" / "custom"):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from provenance import (DEFAULT_CRITICAL_FILES, DEFAULT_ENGINE_FILES,
                        compute_provenance, pin_digest)
from path_guard import (consume_validation_unlock, refuse_frozen,
                        require_validation_unlock)
from research_stats import summary
from trade_pipeline import CONVENTION, load_costs, rule_trades

def _snapshot_dir() -> Path:
    env = os.environ.get("FINCEPT_SNAPSHOT_DIR")
    if not env:
        raise SystemExit(
            "FINCEPT_SNAPSHOT_DIR is required (path to the exported candles snapshot)")
    return Path(env)


def _exports() -> Path:
    return _snapshot_dir() / "candles"


def _specs_path() -> Path:
    return _snapshot_dir() / "account_and_instrument_specs.json"


def _medians_path() -> Path:
    return _snapshot_dir() / "median_spreads.json"


def _families_path() -> Path:
    return _snapshot_dir() / "instrument_families.json"
VALIDATION_START = datetime(2026, 6, 13, 10, 7, 30, tzinfo=timezone.utc)
VALIDATION_END = datetime(2026, 12, 12, 9, 45, tzinfo=timezone.utc)
HOLD = CONVENTION["hold"]
MIN_INDEX = CONVENTION["min_index"]
NOISE_SIMULATIONS = 5000                # protocol section 7
NOISE_SEED = CONVENTION["seed"]         # 20261212, protocol section 7
RISK_PCT = 0.0025                       # protocol section 9 (study risk)
DRAWDOWN_LIMIT_R = 0.10 / RISK_PCT      # 10% of capital at 0.25% risk = 40R


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def load_rows(symbol: str) -> list[dict]:
    path = _exports() / f"{symbol.replace(' ', '_').replace('/', '_')}_M15.csv"
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        s, tf, ts, o, h, l, c, _vol, spread, _rv = line.split(",")
        rows.append({"timestamp": ts, "open": float(o), "high": float(h),
                     "low": float(l), "close": float(c), "spread": float(spread)})
    return rows


def _rollover_flags(rows: list[dict]) -> np.ndarray:
    """One rollover charge when the 20-bar hold spans a UTC date change."""
    dates = np.array([r["timestamp"][:10] for r in rows])
    flags = np.zeros(len(rows), dtype=bool)
    if len(rows) > HOLD:
        flags[:-HOLD] = dates[:-HOLD] != dates[HOLD:]
    return flags


def _window_bounds(rows: list[dict]) -> tuple[int, int]:
    """[start, end) full-series indices whose timestamps are in the window."""
    stamps = [utc(r["timestamp"]) for r in rows]
    return bisect_left(stamps, VALIDATION_START), bisect_right(stamps, VALIDATION_END)


def _median_spread(medians: dict, symbol: str, fallback: float) -> float:
    """Median spread by exact name, then underscore-normalized name."""
    key = symbol.replace(" ", "_").replace("/", "_")
    return float(medians.get(symbol, medians.get(key, fallback)))


def _spread_price(medians: dict, symbol: str, costs: dict) -> float:
    """Protocol section 5: median spread points x instrument point = price."""
    return _median_spread(medians, symbol, float(costs["spread"])) * float(costs["point"])


def collect(family: str, symbols: list[str]) -> tuple[list[dict], dict]:
    from smc import Candle
    trades, series = [], {}
    medians = json.loads(_medians_path().read_text(encoding="utf-8"))
    for symbol in symbols:
        rows = load_rows(symbol)  # full series: golden-identical detection context
        if len(rows) < MIN_INDEX + HOLD + 2:
            continue
        candles = [Candle(symbol, "M15", r["timestamp"], r["open"], r["high"],
                          r["low"], r["close"]) for r in rows]
        costs = load_costs(_specs_path(), symbol, None)
        spread = _spread_price(medians, symbol, costs)  # price units
        found = rule_trades(candles,
                            costs={"spread": spread, "slippage_side": spread})
        series[symbol] = rows
        flags = _rollover_flags(rows)
        for trade in found:
            entry_index = trade["entry_index"]
            if entry_index < MIN_INDEX or entry_index + HOLD >= len(rows):
                continue
            entered = utc(rows[entry_index]["timestamp"])
            if not (VALIDATION_START <= entered <= VALIDATION_END):
                continue
            risk = trade["risk_distance"]
            swap_points = float(costs["swap_long"] if trade["direction"] == "bullish"
                                else costs["swap_short"])
            swap_r = swap_points * float(costs["point"]) / risk  # signed: + credit
            net = trade["net_r"] + (swap_r if flags[entry_index] else 0.0)
            trades.append({"symbol": symbol, "risk": risk,
                           "direction": trade["direction"], "net_r": net,
                           "cost_points": spread + 2.0 * spread,
                           "swap_r": swap_r})
    return trades, series


def _window_gross(open_m, high_m, low_m, close_m, entry, stop, target,
                  longs, risks) -> np.ndarray:
    """Gross R per trade; mirrors trade_outcome bar-by-bar precedence.

    Per bar: gap through the stop fills at the open, else stop (-1R beats a
    same-bar target), else target. Timeout at the close of the 20th bar
    (close_m[:, -1], i.e. close at entry+HOLD).
    """
    gap = np.where(longs[:, None], open_m <= stop[:, None],
                   open_m >= stop[:, None])
    stop_hit = np.where(longs[:, None], low_m <= stop[:, None],
                        high_m >= stop[:, None])
    target_hit = np.where(longs[:, None], high_m >= target[:, None],
                          low_m <= target[:, None])
    event = gap | stop_hit | target_hit
    has = event.any(axis=1)
    first = np.where(has, event.argmax(axis=1), HOLD)
    bounded = np.minimum(first, HOLD - 1)
    ar = np.arange(len(entry))
    at_gap = gap[ar, bounded]
    gap_open = open_m[ar, bounded]
    gap_r = np.where(longs, gap_open - entry, entry - gap_open) / risks
    target_r = np.where(longs, target - entry, entry - target) / risks
    timeout_r = np.where(longs, close_m[:, -1] - entry,
                         entry - close_m[:, -1]) / risks
    out = timeout_r.copy()
    out = np.where(target_hit[ar, bounded] & ~at_gap & ~stop_hit[ar, bounded],
                   target_r, out)
    out = np.where(stop_hit[ar, bounded] & ~at_gap, -1.0, out)
    out = np.where(at_gap, gap_r, out)
    return np.where(has, out, timeout_r)


def random_null(trades: list[dict], series: dict,
                simulations: int = NOISE_SIMULATIONS,
                seed: int = NOISE_SEED) -> list[float]:
    """Random entries in the validation window, same geometry and costs.

    Bounds mirror trade_pipeline.random_entry_means (min_index .. len-hold-2)
    restricted to the validation window of each instrument's full series.
    """
    if not trades:
        return []
    symbols = sorted(series)
    base, length, starts, ends = {}, {}, {}, {}
    open_all, high_all, low_all, close_all, rollover_all = [], [], [], [], []
    offset = 0
    for symbol in symbols:
        rows = series[symbol]
        base[symbol] = offset
        length[symbol] = len(rows)
        starts[symbol], ends[symbol] = _window_bounds(rows)
        open_all.extend(r["open"] for r in rows)
        high_all.extend(r["high"] for r in rows)
        low_all.extend(r["low"] for r in rows)
        close_all.extend(r["close"] for r in rows)
        rollover_all.extend(bool(f) for f in _rollover_flags(rows))
        offset += len(rows)
    open_all, high_all = np.array(open_all), np.array(high_all)
    low_all, close_all = np.array(low_all), np.array(close_all)
    rollover_all = np.array(rollover_all, dtype=bool)
    inst = np.array([symbols.index(t["symbol"]) for t in trades])
    bases = np.array([base[s] for s in symbols])
    lengths = np.array([length[s] for s in symbols])
    starts_a = np.array([starts[s] for s in symbols])
    ends_a = np.array([ends[s] for s in symbols])
    risks = np.array([t["risk"] for t in trades], dtype=float)
    longs = np.array([t["direction"] == "bullish" for t in trades])
    cost_r = np.array([t.get("cost_points", 0.0) for t in trades], dtype=float) / risks
    swap_r = np.array([t.get("swap_r", 0.0) for t in trades], dtype=float)
    lows = bases[inst] + np.maximum(starts_a[inst], MIN_INDEX)
    highs = bases[inst] + np.minimum(ends_a[inst], lengths[inst] - HOLD - 1)
    offsets = np.arange(1, HOLD + 1)
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(simulations):
        absolute = rng.integers(lows, highs)
        index = absolute[:, None] + offsets[None, :]
        entry = close_all[absolute]
        stop = np.where(longs, entry - risks, entry + risks)
        target = np.where(longs, entry + 2 * risks, entry - 2 * risks)
        gross = _window_gross(open_all[index], high_all[index], low_all[index],
                              close_all[index], entry, stop, target, longs, risks)
        net = gross - cost_r + np.where(rollover_all[absolute], swap_r, 0.0)
        means.append(float(net.mean()))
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

    base = datetime(2026, 7, 1, 0, 0, tzinfo=timezone.utc)
    prices = [100 + (i % 5) * 2 - (i % 7) for i in range(120)]
    series = {"A": [{"timestamp": (base + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "open": p, "high": p + 1, "low": p - 1, "close": p}
                    for i, p in enumerate(prices)]}
    trades = [{"symbol": "A", "risk": 1.0, "direction": "bullish", "net_r": 0.5}
              for _ in range(5)]
    first = random_null(trades, series, simulations=20, seed=3)
    second = random_null(trades, series, simulations=20, seed=3)
    other = random_null(trades, series, simulations=20, seed=4)
    check("null has one value per simulation", len(first) == 20)
    check("null is deterministic with one seed", first == second)
    check("another seed changes the null", first != other)
    check("no trades gives an empty null", random_null([], series) == [])
    empty = decide("synthetic", [], {})
    check("no trades -> REJECT_POWER", empty["status"] == "REJECT_POWER", empty)

    def gross(overrides):
        filler = {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.5}
        mats = {k: np.full((1, HOLD), v) for k, v in filler.items()}
        for (field, col), value in overrides.items():
            mats[field][0, col] = value
        return float(_window_gross(mats["open"], mats["high"], mats["low"],
                                   mats["close"], np.array([100.0]),
                                   np.array([99.0]), np.array([102.0]),
                                   np.array([True]), np.array([1.0]))[0])

    check("target before a later gap wins",
          gross({("high", 0): 102.0, ("open", 5): 98.0}) == 2.0)
    check("gap through the stop fills at the open",
          gross({("open", 0): 98.5}) == -1.5)
    check("stop beats target inside one bar",
          gross({("low", 0): 99.0, ("high", 0): 102.0}) == -1.0)
    check("timeout exits at the 20th close",
          gross({}) == 0.5)

    costly = [dict(t, cost_points=10.0) for t in trades]
    with_cost = random_null(costly, series, simulations=20, seed=3)
    check("null deducts the same costs as rule trades",
          all(abs((a - b) + 10.0) < 1e-9 for a, b in zip(with_cost, first)))
    swapped = [dict(t, swap_r=2.0) for t in trades]
    with_swap = random_null(swapped, series, simulations=20, seed=3)
    check("null adds signed swap only on rollover",
          all(a >= b - 1e-12 for a, b in zip(with_swap, first))
          and any(a > b for a, b in zip(with_swap, first)))
    check("median lookup handles normalized keys",
          _median_spread({"Boom_500_Index": 74.0}, "Boom 500 Index", 538.0) == 74.0
          and _median_spread({"EURUSD": 15.0}, "EURUSD", 9.0) == 15.0
          and _median_spread({}, "XAUUSD", 59.0) == 59.0)
    check("spread points converted to price by instrument point",
          abs(_spread_price({"EURUSD": 2.0}, "EURUSD",
                            {"spread": 15.0, "point": 1e-05}) - 2e-05) < 1e-18
          and abs(_spread_price({"Boom_500_Index": 74.0}, "Boom 500 Index",
                                {"spread": 538.0, "point": 0.001}) - 0.074) < 1e-12)
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--unlock", default="VALIDATION_UNLOCKED")
    parser.add_argument("--protocol", default=None)
    parser.add_argument("--bind-commit", default=None)
    parser.add_argument("--pin-sha256", default=None)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if not args.protocol:
        parser.error("--protocol is required: silently defaulting to the "
                     "historical PRE-FNCPT-001 is refused")
    if not args.bind_commit:
        parser.error("--bind-commit is required: the unlock token must be "
                     "bound to a commit (exact line match)")

    try:
        require_validation_unlock(args.unlock, protocol=args.protocol,
                                  commit=args.bind_commit)  # before any file is opened
        _prov = compute_provenance(_ROOT, DEFAULT_CRITICAL_FILES,
                                   DEFAULT_ENGINE_FILES)
        _digest = pin_digest(_prov)
        _lines = {ln.strip() for ln in Path(args.unlock).read_text(
            encoding="utf-8", errors="ignore").splitlines()}
        if _prov["harness_commit"] == "unknown":
            raise PermissionError(
                "validation locked: harness commit unknown, provenance cannot bind")
        if not _prov.get("working_tree_clean", False):
            raise PermissionError(
                "validation locked: working tree dirty, refusing to read")
        if f"commit={_prov['harness_commit']}" not in _lines:
            raise PermissionError(
                "validation locked: token not bound to the running commit")
        if f"pin_sha256={_digest}" not in _lines:
            raise PermissionError(
                "validation locked: pin_sha256 mismatch (token not bound to this tree)")
        if args.pin_sha256 and args.pin_sha256 != _digest:
            raise PermissionError(
                "validation locked: --pin-sha256 does not match recomputed digest")
        out = Path(refuse_frozen(args.out or (Path.cwd() / "validation_read.json")))
        consume_validation_unlock(args.unlock)  # single-use: consumed before reading
    except (PermissionError, ValueError, OSError) as exc:
        print(json.dumps({"status": "LOCKED", "reason": str(exc)}))
        return 2
    try:
        families = json.loads(_families_path().read_text(encoding="utf-8"))["families"]
        report = {"read_utc": datetime.now(timezone.utc).isoformat(),
                  "validation_start_utc": VALIDATION_START.isoformat(),
                  "validation_end_utc": VALIDATION_END.isoformat(),
                  "risk_pct": RISK_PCT, "drawdown_limit_r": DRAWDOWN_LIMIT_R,
                  "noise": {"simulations": NOISE_SIMULATIONS, "seed": NOISE_SEED,
                            "rng": "numpy.random.default_rng (PCG64)",
                            "numpy": np.__version__,
                            "python": platform.python_version()},
                  "convention": {k: v for k, v in CONVENTION.items()
                                 if k != "simulations"},
                  "overall_status_rule": "EDGE only if both primary families EDGE",
                  "families": {}}
        for family, symbols in families.items():
            trades, series = collect(family, symbols)
            report["families"][family] = decide(family, trades, series)
        statuses = [row["status"] for row in report["families"].values()]
        report["overall_status"] = (
            "EDGE" if statuses and all(s == "EDGE" for s in statuses)
            else "REJECT_POWER" if "REJECT_POWER" in statuses else "NO_EDGE")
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
