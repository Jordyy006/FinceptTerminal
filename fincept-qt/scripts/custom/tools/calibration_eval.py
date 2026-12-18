#!/usr/bin/env python3
"""PRE-FNCPT-002 calibration evaluation (offline, read-only over G2 exports).

Definitions: FQI-002-H23_DEFINITIONS_DRAFT.md (draft v1, decider-accepted
2026-12-16) + PRE-FNCPT-002_FROZEN.md §4/§5/§6 + statistical protocol
FQI-002-07. Inputs are the collector's fixed-range exports only
(manifest + quality + CSVs); nothing here touches MT5 or orders (D-6).

Declared harness constants (frozen by this file's hash before the run):
  COMMISSION_R = 0.02 per trade (in the cost_R guard numerator)
  SLIPPAGE_PER_SIDE = 0.25 x median spread (price units), both sides
  MIN_STOP_ATR = 0.5 (draft common rule), COST_GUARD_R = 0.15 (frozen)
  HORIZON_BARS_M15 = 20, TARGET_R = 2.0 (frozen geometry)
  ALPHA_PER_TEST = 0.05/6 (frozen N=6), bootstrap seed 20261215 (frozen)
Status rule (calibration only): mean<=0 -> REJECTED; mean>0 but
bootstrap lower bound (alpha/test one-sided) <= 0 -> INSUFFICIENT_DATA;
lower bound > 0 -> PROMISING. XAUUSD is always DESCRIPTIVE.
"""

from __future__ import annotations

import bisect
import csv
import hashlib
import json
import math
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
TOOLS = HERE.parent
SMC_DIR = REPO / "scripts/custom/trading_engines/smc"
for p in (str(TOOLS), str(SMC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402

import smc_experimental as x  # noqa: E402
import sync_bootstrap as sb  # noqa: E402
import power_calc  # noqa: E402
from smc import Candle, analyze, parse_timestamp  # noqa: E402
from mtf import bias_from_structure  # noqa: E402

COLLECTION_DIR = (REPO.parents[1] / "SMC-LONG-HISTORY"
                  / "PRE-FNCPT-002-calibration")
REPORT_NAME = "calibration_report_v1.json"

COMMISSION_R = 0.02
SLIPPAGE_PER_SIDE_FRACTION = 0.25
COST_GUARD_R = 0.15
MIN_STOP_ATR = 0.5
HORIZON = 20
TARGET_R = 2.0
ALPHA_PER_TEST = 0.05 / 6.0
BOOTSTRAP_SEED = 20261215
BOOTSTRAP_DRAWS = 10000
RANDOM_SEED = 20261215
RANDOM_TRADES_PER_SYMBOL = 4000

PERIMETERS = {
    "S": {"symbols": ["Volatility 75 (1s) Index"], "delta": 0.10},
    "F": {"symbols": ["EURUSD", "GBPUSD"], "delta": 0.15},
    "X": {"symbols": ["XAUUSD"], "delta": None},  # descriptive only
}


class LazyBias:
    """HTF bias computed on demand (cached per HTF bar), causal."""

    def __init__(self, candles, timeframe, window=300):
        self.candles = candles
        self.window = window
        delta = timedelta(minutes=x.TF_MINUTES[timeframe])
        self.close_times = [parse_timestamp(c.timestamp) + delta for c in candles]
        self.cache: dict[int, str] = {}

    def at(self, close_ts: datetime) -> str:
        j = bisect.bisect_right(self.close_times, close_ts) - 1
        if j < 0:
            return "neutral"
        if j not in self.cache:
            prefix = self.candles[max(0, j - self.window + 1):j + 1]
            self.cache[j] = bias_from_structure(analyze(prefix))
        return self.cache[j]


def load_candles(collection: Path, symbol: str, tf: str):
    path = collection / f"{symbol.replace(' ', '_')}_{tf}.csv"
    candles, spreads = [], []
    with path.open(newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("is_closed") != "true":
                continue
            candles.append(Candle(symbol, tf, row["timestamp_utc"],
                                  float(row["open"]), float(row["high"]),
                                  float(row["low"]), float(row["close"]),
                                  volume=float(row["tick_volume"] or 0)))
            if row.get("spread_points"):
                spreads.append(int(row["spread_points"]))
    return candles, spreads


def simulate(m15, entry_idx, direction, entry_price, stop_price, horizon=HORIZON):
    """Frozen geometry: gap fills at open; intrabar stop before target."""
    risk = abs(entry_price - stop_price)
    if risk <= 0:
        return None
    target = entry_price + direction * TARGET_R * risk
    last = min(entry_idx + horizon - 1, len(m15) - 1)
    for i in range(entry_idx, last + 1):
        b = m15[i]
        if direction > 0:
            if b.open <= stop_price:
                return i, b.open, "gap_stop"
            if b.open >= target:
                return i, b.open, "gap_target"
            if b.low <= stop_price:
                return i, stop_price, "stop"
            if b.high >= target:
                return i, target, "target"
        else:
            if b.open >= stop_price:
                return i, b.open, "gap_stop"
            if b.open <= target:
                return i, b.open, "gap_target"
            if b.high >= stop_price:
                return i, stop_price, "stop"
            if b.low <= target:
                return i, target, "target"
    return last, m15[last].close, "time"


def outcome_trade(m15, spreads_median_pts, point, atr, sig, funnel):
    entry_idx = sig.signal_index + 1
    if entry_idx >= len(m15):
        funnel["no_next_bar"] += 1
        return None
    atr_sig = atr[sig.signal_index]
    if atr_sig is None:
        funnel["no_atr"] += 1
        return None
    # No entry-bar annulment for H3: the entry is at this bar's OPEN, so its
    # close is future information (FQI-002-09 look-ahead). The causal
    # invalidation already lives in the detector: detect_h3 breaks without a
    # signal when the touch bar closes beyond the far edge, i.e. at signal
    # close - before entry. Keeping the old check made H3 profitable on pure
    # random walks (negative control: +0.30R, lb>0, PROMISING).
    entry_price = m15[entry_idx].open
    risk = abs(entry_price - sig.stop_level)
    if risk < MIN_STOP_ATR * atr_sig:
        funnel["excluded_small_stop"] += 1
        return None
    spread_price = spreads_median_pts * point
    cost_r = spread_price / risk + COMMISSION_R
    if cost_r > COST_GUARD_R:
        funnel["excluded_cost_guard"] += 1
        return None
    sim = simulate(m15, entry_idx, sig.direction, entry_price, sig.stop_level)
    if sim is None:
        funnel["bad_geometry"] += 1
        return None
    exit_idx, exit_price, reason = sim
    gross_r = sig.direction * (exit_price - entry_price) / risk
    slippage_r = 2 * SLIPPAGE_PER_SIDE_FRACTION * spread_price / risk
    entry_ts = parse_timestamp(m15[entry_idx].timestamp)
    exit_ts = parse_timestamp(m15[exit_idx].timestamp) + timedelta(minutes=15)
    return {
        "entry_utc": entry_ts, "exit_utc": exit_ts, "symbol": sig.symbol,
        "net_r": gross_r - cost_r - slippage_r, "gross_r": gross_r,
        "entry_price": entry_price, "exit_price": exit_price,
        "direction_sign": sig.direction, "risk_distance": risk,
        "detector": sig.detector, "signal_index": sig.signal_index,
        "entry_index": entry_idx, "exit_reason": reason,
        "object_id": sig.object_id, "cost_r": cost_r,
    }


def trend_signals(symbol, h1, h4, m15):
    """Benchmark spec: H1 breakout of prior-20 high/low + SMA20 H4 slope."""
    h4_closes = [c.close for c in h4]
    h4_close_times = [parse_timestamp(c.timestamp) + timedelta(hours=4) for c in h4]
    m15_times = [parse_timestamp(c.timestamp) for c in m15]
    atr_h1 = x.atr_series(h1)
    out = []
    for t in range(20, len(h1)):
        c = h1[t]
        prior = h1[t - 20:t]
        long = c.close > max(p.high for p in prior)
        short = c.close < min(p.low for p in prior)
        if not (long or short):
            continue
        close_ts = parse_timestamp(c.timestamp) + timedelta(hours=1)
        j = bisect.bisect_right(h4_close_times, close_ts) - 1
        if j < 20:
            continue
        sma_now = sum(h4_closes[j - 19:j + 1]) / 20.0
        sma_prev = sum(h4_closes[j - 20:j]) / 20.0
        slope = sma_now - sma_prev
        if long and slope > 0:
            direction = +1
        elif short and slope < 0:
            direction = -1
        else:
            continue
        if atr_h1[t] is None:
            continue
        entry_idx = bisect.bisect_left(m15_times, close_ts)
        if entry_idx >= len(m15):
            continue
        out.append({
            "detector": "TREND", "symbol": symbol,
            "signal_index": entry_idx - 1, "entry_index": entry_idx,
            "direction": direction, "entry_price": c.close,
            "stop_price": c.close - direction * atr_h1[t],
            "object_id": f"breakout@{t}",
        })
    return out


def benchmark_trade(m15, spreads_median_pts, point, entry_idx, direction,
                    entry_price, stop_price):
    risk = abs(entry_price - stop_price)
    if risk <= 0 or entry_idx >= len(m15):
        return None
    spread_price = spreads_median_pts * point
    cost_r = spread_price / risk + COMMISSION_R
    sim = simulate(m15, entry_idx, direction, entry_price, stop_price)
    if sim is None:
        return None
    exit_idx, exit_price, reason = sim
    gross_r = direction * (exit_price - entry_price) / risk
    slippage_r = 2 * SLIPPAGE_PER_SIDE_FRACTION * spread_price / risk
    return {
        "entry_utc": parse_timestamp(m15[entry_idx].timestamp),
        "exit_utc": parse_timestamp(m15[exit_idx].timestamp) + timedelta(minutes=15),
        "symbol": m15[entry_idx].symbol, "net_r": gross_r - cost_r - slippage_r,
        "gross_r": gross_r, "entry_price": entry_price, "exit_price": exit_price,
        "direction_sign": direction, "risk_distance": risk,
        "detector": "BENCH", "signal_index": entry_idx - 1,
        "entry_index": entry_idx, "exit_reason": reason,
        "object_id": "bench", "cost_r": cost_r,
    }


def random_benchmark(m15, atr, spreads_median_pts, point, rng, count):
    trades = []
    n = len(m15)
    for _ in range(count):
        idx = int(rng.integers(60, max(61, n - HORIZON)))
        if atr[idx] is None:
            continue
        direction = 1 if rng.random() < 0.5 else -1
        entry = m15[idx].open
        stop = entry - direction * atr[idx]
        t = benchmark_trade(m15, spreads_median_pts, point, idx, direction,
                            entry, stop)
        if t:
            trades.append(t)
    return trades


def bootstrap_lb(trades):
    """Synchronized weekly bootstrap; one-sided lower bound at ALPHA_PER_TEST."""
    blocks = sb.make_blocks(trades)
    if not blocks:
        return None
    draws = sb.draw_block_indices(len(blocks), BOOTSTRAP_DRAWS, BOOTSTRAP_SEED)
    means = []
    for draw in draws:
        sampled = []
        for idx in draw:
            sampled.extend(blocks[idx][1])
        means.append(sb.replay_portfolio(sampled)["mean_r"])
    arr = np.array(means)
    return {
        "n_blocks": len(blocks),
        "mean_r_boot": float(arr.mean()),
        "lb_alpha": float(np.percentile(arr, ALPHA_PER_TEST * 100.0)),
        "ci95": [float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))],
    }


def n_min(delta, p_win):
    z_a = statistics.NormalDist().inv_cdf(1.0 - ALPHA_PER_TEST)
    z_p = statistics.NormalDist().inv_cdf(0.80)
    sigma = power_calc.sigma_r(p_win)
    return int(math.ceil(((z_a + z_p) * sigma / delta) ** 2)), sigma


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    collection = COLLECTION_DIR
    catalog = json.loads((collection / "catalog.json").read_text(encoding="utf-8"))
    catalog = catalog.get("catalog", catalog)
    rng = np.random.default_rng(RANDOM_SEED)
    report = {
        "meta": {
            "collection_dir": str(collection),
            "manifest_sha256": sha256_file(collection / "manifest.json"),
            "catalog_sha256": sha256_file(collection / "catalog.json"),
            "detector_version": x.DETECTOR_VERSION,
            "constants": {
                "commission_r": COMMISSION_R,
                "slippage_per_side_fraction_of_spread": SLIPPAGE_PER_SIDE_FRACTION,
                "cost_guard_r": COST_GUARD_R, "min_stop_atr": MIN_STOP_ATR,
                "horizon_m15": HORIZON, "target_r": TARGET_R,
                "alpha_per_test": ALPHA_PER_TEST,
                "bootstrap_seed": BOOTSTRAP_SEED, "bootstrap_draws": BOOTSTRAP_DRAWS,
            },
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "perimeters": {},
    }
    symbol_data = {}
    for per_name, per in PERIMETERS.items():
        per_out = {"symbols": per["symbols"], "delta": per["delta"], "detectors": {}}
        pooled = {d: [] for d in ("H1", "H2", "H3")}
        trend_trades, random_trades = [], []
        for symbol in per["symbols"]:
            if symbol not in symbol_data:
                m15, spreads = load_candles(collection, symbol, "M15")
                h1, _ = load_candles(collection, symbol, "H1")
                h4, _ = load_candles(collection, symbol, "H4")
                point = float(catalog[symbol]["point"])
                symbol_data[symbol] = {
                    "m15": m15, "h1": h1, "h4": h4, "point": point,
                    "median_spread_pts": float(statistics.median(spreads)) if spreads else 0.0,
                }
            data = symbol_data[symbol]
            m15, point = data["m15"], data["point"]
            med_spread = data["median_spread_pts"]
            atr = x.atr_series(m15)
            h1b = LazyBias(data["h1"], "H1")
            h4b = LazyBias(data["h4"], "H4")
            funnel = {d: {k: 0 for k in ("no_next_bar", "no_atr",
                                                                                    "excluded_small_stop",
                                          "excluded_cost_guard",
                                          "bad_geometry")}
                      for d in ("H1", "H2", "H3")}
            sym_signals = {
                "H1": x.detect_h1(m15, h1b, h4b),
                "H2": x.detect_h2(m15, h1b),
                "H3": x.detect_h3(m15, h1b, h4b),
            }
            for det, sigs in sym_signals.items():
                f = funnel[det]
                f["generated"] = len(sigs)
                for sig in sigs:
                    t = outcome_trade(m15, med_spread, point, atr, sig, f)
                    if t:
                        pooled[det].append(t)
            for sig in trend_signals(symbol, data["h1"], data["h4"], m15):
                t = benchmark_trade(m15, med_spread, point, sig["entry_index"],
                                    sig["direction"], sig["entry_price"],
                                    sig["stop_price"])
                if t:
                    trend_trades.append(t)
            random_trades += random_benchmark(m15, atr, med_spread, point, rng,
                                              RANDOM_TRADES_PER_SYMBOL)
            per_out.setdefault("funnels", {})[symbol] = funnel
        # capacity replay + stats per detector
        for det, trades in pooled.items():
            rep = sb.replay_portfolio(trades) if trades else None
            accepted = rep["accepted"] if rep else []
            boot = bootstrap_lb(accepted) if accepted else None
            mean_r = float(np.mean([t["net_r"] for t in accepted])) if accepted else 0.0
            if per_name == "X":
                status = "DESCRIPTIVE"
            elif not accepted or mean_r <= 0:
                status = "REJECTED"
            elif boot and boot["lb_alpha"] > 0:
                status = "PROMISING"
            else:
                status = "INSUFFICIENT_DATA"
            p_win = (sum(1 for t in accepted if t["net_r"] > 0) / len(accepted)) if accepted else 0.0
            entry = {
                "n_simulated": len(trades),
                "n_accepted": rep["n_accepted"] if rep else 0,
                "n_refused_capacity": rep["n_refused"] if rep else 0,
                "mean_net_r": mean_r,
                "win_rate": p_win,
                "drawdown_r": rep["realized_drawdown_r"] if rep else 0.0,
                "bootstrap": boot,
                "status": status,
            }
            if per["delta"] and accepted:
                nmin, sigma = n_min(per["delta"], p_win)
                entry["n_min_power80"] = nmin
                entry["sigma_r_used"] = sigma
                entry["n_vs_nmin"] = "ABOVE" if len(accepted) >= nmin else "BELOW"
            per_out["detectors"][det] = entry
            per_out.setdefault("_accepted", {})[det] = accepted
        # benchmarks (descriptive unless superiority is frozen as gating;
        # calibration reports both, gates nothing on trend delta)
        trend_rep = sb.replay_portfolio(trend_trades) if trend_trades else None
        per_out["benchmark_trend"] = {
            "n_simulated": len(trend_trades),
            "n_accepted": trend_rep["n_accepted"] if trend_rep else 0,
            "mean_net_r": trend_rep["mean_r"] if trend_rep else 0.0,
        }
        if random_trades:
            rvals = np.array([t["net_r"] for t in random_trades])
            per_out["benchmark_random"] = {
                "n": len(random_trades),
                "mean_net_r": float(rvals.mean()),
                "p99_single": float(np.percentile(rvals, 99)),
            }
        accepted_map = per_out.pop("_accepted", {})
        # selection rule (pre-registered): highest lb_alpha among PROMISING
        if per_name in ("S", "F"):
            cands = [(d, e) for d, e in per_out["detectors"].items()
                     if e["status"] == "PROMISING" and e["bootstrap"]]
            if cands:
                best_det, best = max(cands, key=lambda kv: kv[1]["bootstrap"]["lb_alpha"])
                per_out["selected_candidate"] = {
                    "detector": best_det,
                    "lb_alpha": best["bootstrap"]["lb_alpha"],
                    "n_accepted": best["n_accepted"],
                    "meaning": "lock by hash before any validation read",
                }
            else:
                per_out["selected_candidate"] = None
        report["perimeters"][per_name] = per_out
    out_path = collection / REPORT_NAME
    out_path.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps({
        "report": str(out_path),
        "perimeters": {
            k: {d: {"status": v["status"], "n": v["n_accepted"],
                    "mean_r": round(v["mean_net_r"], 4),
                    "lb": (round(v["bootstrap"]["lb_alpha"], 4) if v["bootstrap"] else None)}
                for d, v in p["detectors"].items()}
            for k, p in report["perimeters"].items()
        },
    }, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
