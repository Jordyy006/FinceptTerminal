#!/usr/bin/env python3
"""Exploratory off-protocol strategy screening (decider request 2026-12-16).

Strategies derived from external literature found via Exa, retested on
the already-collected calibration window with the SAME outcome
machinery as calibration_eval (entry next open, frozen geometry
2R/20 bars, declared costs, capacity replay, synchronized bootstrap):

  S4 SWEEP-CONT   SSRN 7430998: equal-high/low levels (2+ swings within
                  0.25*ATR14), first touch only; a close beyond the
                  level trades CONTINUATION (paper: 65/66 folds chose
                  continuation over textbook reversal). Stop just
                  inside the level -0.25*ATR buffer... outside the
                  level on the entry side (level -/+ buffer).
  S5 FADE-CHOCH   SSRN flagship: the textbook CHoCH+FVG/OB continuation
                  read is faded. Implemented as H1-detector signals
                  flipped, stop beyond the signal bar extreme
                  +0.25*ATR buffer. M15 (paper flagship was H1 FX).
  S6 DONCHIAN20   Turtle System-1 adapted: H1 close breaks prior-20
                  high/low (no SMA filter, unlike the frozen trend
                  benchmark), entry at H1 close, stop 1.0*ATR14(H1)
                  (benchmark-spec geometry, not Turtle 2N exits).
  S7 BOLLINGER-REVERSION  BB(20, 2.0) on M15: long when close re-enters
                  above the lower band after closing below it (mirror
                  short), stop beyond signal bar extreme +/-0.25*ATR.

Screening only: bootstrap 2000 draws declared; 20 symbols x 4 strategies
outside the frozen N=6 multiplicity budget. Nothing here is promotable;
the locked S-H3 candidate is unchanged.
"""

from __future__ import annotations

import bisect
import json
import statistics
import sys
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve()
for p in (str(HERE.parent), str(HERE.parents[1] / "trading_engines/smc")):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402

import calibration_eval as ce  # noqa: E402
import smc_experimental as x  # noqa: E402
import sync_bootstrap as sb  # noqa: E402
from smc import parse_timestamp, swing_points  # noqa: E402

ce.BOOTSTRAP_DRAWS = 2000

SYNTH_DIR = ce.REPO.parents[1] / "SMC-LONG-HISTORY" / "PRE-FNCPT-002-synth-explore"
CALIB_DIR = ce.REPO.parents[1] / "SMC-LONG-HISTORY" / "PRE-FNCPT-002-calibration"
UNIVERSE = [
    (SYNTH_DIR, "Jump 10 Index"), (SYNTH_DIR, "Jump 25 Index"),
    (SYNTH_DIR, "Jump 50 Index"), (SYNTH_DIR, "Jump 75 Index"),
    (SYNTH_DIR, "Jump 100 Index"),
    (SYNTH_DIR, "Ladder Volatility Down Index"),
    (SYNTH_DIR, "Ladder Volatility Up Index"),
    (SYNTH_DIR, "Volatility 10 Index"), (SYNTH_DIR, "Volatility 10 (1s) Index"),
    (SYNTH_DIR, "Volatility 25 Index"), (SYNTH_DIR, "Volatility 25 (1s) Index"),
    (SYNTH_DIR, "Volatility 50 Index"), (SYNTH_DIR, "Volatility 50 (1s) Index"),
    (SYNTH_DIR, "Volatility 75 Index"),
    (SYNTH_DIR, "Volatility 100 Index"), (SYNTH_DIR, "Volatility 100 (1s) Index"),
    (CALIB_DIR, "EURUSD"), (CALIB_DIR, "GBPUSD"), (CALIB_DIR, "XAUUSD"),
]


def sig_sweep_cont(m15):
    atr = x.atr_series(m15)
    swings = swing_points(m15)
    out = []
    spent = set()
    last_high = None
    last_low = None
    levels = []  # (level_price, kind, register_index)
    for s in swings:
        a = atr[s.index]
        if a is None:
            continue
        if s.kind in ("HH", "LH"):
            if last_high is not None and abs(s.price - last_high.price) <= 0.25 * a:
                levels.append((max(s.price, last_high.price), "high", s.index + 2))
            last_high = s
        else:
            if last_low is not None and abs(s.price - last_low.price) <= 0.25 * a:
                levels.append((min(s.price, last_low.price), "low", s.index + 2))
            last_low = s
    for li, (level, kind, reg) in enumerate(levels):
        for j in range(reg, len(m15)):
            c = m15[j]
            if kind == "high" and c.high > level:
                if c.close > level and atr[j] is not None:
                    out.append(x.Signal("S4", c.symbol, j, +1,
                                        level - x.STOP_BUFFER_ATR * atr[j],
                                        f"eqhigh@{level:.10g}#{li}"))
                break
            if kind == "low" and c.low < level:
                if c.close < level and atr[j] is not None:
                    out.append(x.Signal("S4", c.symbol, j, -1,
                                        level + x.STOP_BUFFER_ATR * atr[j],
                                        f"eqlow@{level:.10g}#{li}"))
                break
    return out


def sig_fade_choch(m15, h1b, h4b):
    atr = x.atr_series(m15)
    orig = x.detect_h1(m15, h1b, h4b)
    out = []
    for s in orig:
        a = atr[s.signal_index]
        if a is None:
            continue
        c = m15[s.signal_index]
        if s.direction > 0:  # fade bullish -> short, stop above bar high
            stop = c.high + x.STOP_BUFFER_ATR * a
            out.append(x.Signal("S5", s.symbol, s.signal_index, -1, stop,
                                "fade:" + s.object_id))
        else:
            stop = c.low - x.STOP_BUFFER_ATR * a
            out.append(x.Signal("S5", s.symbol, s.signal_index, +1, stop,
                                "fade:" + s.object_id))
    return out


def sig_bollinger(m15):
    atr = x.atr_series(m15)
    closes = [c.close for c in m15]
    out = []
    for t in range(20, len(m15)):
        window = closes[t - 20:t]
        mean = sum(window) / 20.0
        sd = statistics.pstdev(window)
        if sd <= 0 or atr[t] is None:
            continue
        prev_window = closes[t - 21:t - 1] if t >= 21 else None
        if prev_window is None:
            continue
        pmean = sum(prev_window) / 20.0
        psd = statistics.pstdev(prev_window)
        lower, upper = mean - 2.0 * sd, mean + 2.0 * sd
        plower, pupper = pmean - 2.0 * psd, pmean + 2.0 * psd
        c = closes[t]
        if closes[t - 1] < plower and c >= lower:
            out.append(x.Signal("S7", m15[t].symbol, t, +1,
                                m15[t].low - x.STOP_BUFFER_ATR * atr[t],
                                f"bb-reentry@{t}"))
        elif closes[t - 1] > pupper and c <= upper:
            out.append(x.Signal("S7", m15[t].symbol, t, -1,
                                m15[t].high + x.STOP_BUFFER_ATR * atr[t],
                                f"bb-reentry@{t}"))
    return out


def donchian_trades(symbol, h1, m15, med_spread, point):
    atr_h1 = x.atr_series(h1)
    m15_times = [parse_timestamp(c.timestamp) for c in m15]
    trades = []
    for t in range(20, len(h1)):
        c = h1[t]
        prior = h1[t - 20:t]
        if c.close > max(p.high for p in prior):
            direction = +1
        elif c.close < min(p.low for p in prior):
            direction = -1
        else:
            continue
        if atr_h1[t] is None:
            continue
        close_ts = parse_timestamp(c.timestamp) + timedelta(hours=1)
        entry_idx = bisect.bisect_left(m15_times, close_ts)
        stop = c.close - direction * atr_h1[t]
        tr = ce.benchmark_trade(m15, med_spread, point, entry_idx, direction,
                                c.close, stop)
        if tr:
            tr["detector"] = "S6"
            tr["object_id"] = f"donchian20@{t}"
            trades.append(tr)
    return trades


def load_universe():
    data = {}
    catalogs = {}
    for coll, _ in UNIVERSE:
        if coll not in catalogs:
            raw = json.loads((coll / "catalog.json").read_text(encoding="utf-8"))
            catalogs[coll] = raw.get("catalog", raw)
    for coll, symbol in UNIVERSE:
        m15, spreads = ce.load_candles(coll, symbol, "M15")
        point = float(catalogs[coll][symbol]["point"])
        data[symbol] = {
            "coll": coll, "m15": m15, "point": point,
            "med_spread": float(statistics.median(spreads)) if spreads else 0.0,
        }
    return data


def main() -> int:
    data = load_universe()
    results = {}
    for symbol, d in data.items():
        m15, point, med = d["m15"], d["point"], d["med_spread"]
        atr = x.atr_series(m15)
        h1_c, _ = ce.load_candles(d["coll"], symbol, "H1")
        h4_c, _ = ce.load_candles(d["coll"], symbol, "H4")
        h1b = ce.LazyBias(h1_c, "H1")
        h4b = ce.LazyBias(h4_c, "H4")
        funnel_template = {k: 0 for k in ("no_next_bar", "no_atr",
                                          "annulled_h3_entry_bar",
                                          "excluded_small_stop",
                                          "excluded_cost_guard",
                                          "bad_geometry")}
        per_strat = {}
        sig_map = {
            "S4": sig_sweep_cont(m15),
            "S5": sig_fade_choch(m15, h1b, h4b),
            "S7": sig_bollinger(m15),
        }
        for strat, sigs in sig_map.items():
            funnel = dict(funnel_template)
            trades = []
            for sig in sigs:
                t = ce.outcome_trade(m15, med, point, atr, sig, funnel)
                if t:
                    trades.append(t)
            per_strat[strat] = (trades, funnel)
        d_trades = donchian_trades(symbol, h1_c, m15, med, point)
        per_strat["S6"] = (d_trades, dict(funnel_template))
        results[symbol] = {}
        for strat, (trades, funnel) in per_strat.items():
            rep = sb.replay_portfolio(trades) if trades else None
            accepted = rep["accepted"] if rep else []
            boot = ce.bootstrap_lb(accepted) if accepted else None
            mean_r = float(np.mean([t["net_r"] for t in accepted])) if accepted else 0.0
            if not accepted or mean_r <= 0:
                status = "REJECTED"
            elif boot and boot["lb_alpha"] > 0:
                status = "PROMISING"
            else:
                status = "INSUFFICIENT_DATA"
            results[symbol][strat] = {
                "status": status, "n_accepted": len(accepted),
                "mean_net_r": mean_r,
                "lb_alpha": boot["lb_alpha"] if boot else None,
                "funnel": funnel,
            }
        print(symbol, {s: (v["status"], round(v["mean_net_r"], 3), v["n_accepted"])
                       for s, v in results[symbol].items()}, flush=True)
    out = SYNTH_DIR / "strategy_explore_report_v1.json"
    out.write_text(json.dumps({
        "kind": "EXPLORATORY screening (Exa-derived strategies S4-S7); not confirmatory",
        "bootstrap_draws": ce.BOOTSTRAP_DRAWS,
        "results": results,
    }, indent=1, default=str), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
