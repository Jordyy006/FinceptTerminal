#!/usr/bin/env python3
"""Mega screening: declared cell grid over already-collected data.

PRE-REGISTERED GRID (written before running, decider request 2026-12-19):
  detectors  : H1, H2, H3 (corrected), DRIFT, TREND(benchmark), RANDOM
  instruments: calibration group (EURUSD/GBPUSD/XAUUSD/V75-1s) and
               synth-explore group (17), pooled per group and per symbol
  signal TFs : M15 (native data) and M5 (resampled from M15: 3-bar
               aggregation - a declared PROXY for signal frequency only;
               no M5 tick truth exists locally, no M1 data at all)
  HTF bias   : H1/H4 native for M15; for M5 proxies, H1/H4 from native
  metrics    : per-cell mean net R (frozen costs), win rate, n, bootstrap
               lb at alpha 0.05/6 (2000 draws declared screening variant)
  split      : IS before 2025-09-12 / OOS after (same signing rule as
               before: OOS lb>0 AND IS same sign AND n_oos>=100)

EXPLORATORY ONLY: dozens of looks outside any multiplicity budget.
Nothing here is locked, promoted or traded automatically without a
fresh protocol + virgin tranche. Drift M5 confirmatory collection
continues separately under its frozen protocol (this screening does
not read the validation tranches).
"""

from __future__ import annotations

import bisect
import json
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
for p in (str(HERE.parent), str(HERE.parents[1] / "trading_engines" / "smc")):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402

import calibration_eval as ce  # noqa: E402
import smc_experimental as x  # noqa: E402
import timeframe_params as tp  # noqa: E402
import sync_bootstrap as sb  # noqa: E402
from smc import Candle, parse_timestamp  # noqa: E402

ce.BOOTSTRAP_DRAWS = 2000
SPLIT = datetime(2025, 9, 12, tzinfo=timezone.utc)
ROOT = ce.REPO.parents[1] / "SMC-LONG-HISTORY"
GROUPS = {
    "CALIB": ROOT / "PRE-FNCPT-002-calibration",
    "SYNTH": ROOT / "PRE-FNCPT-002-synth-explore",
}


def resample_m15_to_m5(m15):
    out = []
    step = timedelta(minutes=15)
    for i in range(0, len(m15) - 2, 3):
        seg = m15[i:i + 3]
        ts = seg[0].timestamp
        out.append(Candle(seg[0].symbol, "M5", ts, seg[0].open,
                          max(c.high for c in seg), min(c.low for c in seg),
                          seg[-1].close,
                          volume=sum(c.volume for c in seg)))
    return out


class Bias:
    def __init__(self, candles, minutes):
        self.candles = candles
        self.ct = [parse_timestamp(c.timestamp) + timedelta(minutes=minutes)
                   for c in candles]
        from smc import analyze
        from mtf import bias_from_structure
        self._an, self._bias = analyze, bias_from_structure
        self.cache = {}

    def at(self, ts):
        j = bisect.bisect_right(self.ct, ts) - 1
        if j < 0:
            return "neutral"
        if j not in self.cache:
            self.cache[j] = self._bias(self._an(
                self.candles[max(0, j - 299):j + 1]))
        return self.cache[j]


def stats_for(trades):
    if not trades:
        return {"n": 0, "mean": 0.0, "lb": None}
    rep = sb.replay_portfolio(trades)
    acc = rep["accepted"]
    if not acc:
        return {"n": 0, "mean": 0.0, "lb": None}
    boot = ce.bootstrap_lb(acc)
    return {"n": len(acc),
            "mean": round(float(np.mean([t["net_r"] for t in acc])), 4),
            "win": round(sum(1 for t in acc if t["net_r"] > 0) / len(acc), 3),
            "lb": (round(boot["lb_alpha"], 4) if boot else None)}


def evaluate(trades):
    is_t = [t for t in trades if t["entry_utc"] < SPLIT]
    oos_t = [t for t in trades if t["entry_utc"] >= SPLIT]
    s_is, s_oos, s_full = stats_for(is_t), stats_for(oos_t), stats_for(trades)
    alive = (s_oos["mean"] > 0 and (s_oos["lb"] or -1) > 0
             and s_is["mean"] > 0 and s_oos["n"] >= 100)
    return {"alive": alive, "is": s_is, "oos": s_oos, "full": s_full}


def main() -> int:
    results = {}
    for gname, coll in GROUPS.items():
        raw = json.loads((coll / "catalog.json").read_text(encoding="utf-8"))
        catalog = raw.get("catalog", raw)
        pooled = {}
        for symbol in sorted(catalog):
            m15, spreads = ce.load_candles(coll, symbol, "M15")
            h1, _ = ce.load_candles(coll, symbol, "H1")
            h4, _ = ce.load_candles(coll, symbol, "H4")
            if len(m15) < 1200:
                continue
            point = float(catalog[symbol]["point"])
            med = float(statistics.median(spreads)) if spreads else 0.0
            for tf, series in (("M15", m15), ("M5", resample_m15_to_m5(m15))):
                horizon = tp.bars_for("COMMON", "horizon", tf)
                orig_sim = ce.simulate
                ce.simulate = lambda *a, _h=horizon, **k: orig_sim(*a, horizon=_h, **k)
                atr = x.atr_series(series)
                h1b, h4b = Bias(h1, 60), Bias(h4, 240)
                funnel = {k: 0 for k in ("no_next_bar", "no_atr",
                                         "excluded_small_stop",
                                         "excluded_cost_guard", "bad_geometry")}
                sig_map = {
                    "H1": x.detect_h1(series, h1b, h4b, tf=tf),
                    "H2": x.detect_h2(series, h1b, tf=tf),
                    "H3": x.detect_h3(series, h1b, h4b, tf=tf),
                    "DRIFT": x.detect_drift(series, tf=tf),
                }
                cell = {}
                for det, sigs in sig_map.items():
                    trades = [t for t in (
                        ce.outcome_trade(series, med, point, atr, s, funnel)
                        for s in sigs) if t]
                    pooled.setdefault((tf, det), []).extend(trades)
                    cell[det] = stats_for(trades)
                ce.simulate = orig_sim
                results.setdefault(symbol, {})[tf] = cell
            print(symbol, "done", flush=True)
        results[gname + "_POOLED"] = {
            f"{tf}-{det}": evaluate(trs)
            for (tf, det), trs in sorted(pooled.items())
        }
    out = ROOT / "PRE-FNCPT-002-synth-explore" / "mega_backtest_v1.json"
    out.write_text(json.dumps({
        "kind": "EXPLORATORY mega screening (pre-registered grid); nothing promotable",
        "results": results,
    }, indent=1, default=str), encoding="utf-8")
    print("wrote", out)
    for g in ("CALIB_POOLED", "SYNTH_POOLED"):
        print("==", g)
        for k, v in results[g].items():
            print(" ", k, "ALIVE" if v["alive"] else "dead",
                  "IS", v["is"]["mean"], v["is"]["n"],
                  "| OOS", v["oos"]["mean"], v["oos"]["lb"], v["oos"]["n"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
