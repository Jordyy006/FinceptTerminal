#!/usr/bin/env python3
"""Own-strategy screening (pre-registered in FQI-002-OWN-STRATEGIES.md).

Hypotheses A DISP-CONT, B BRK-RETEST, C SQUEEZE, D JUMP-DRIFT over the
already-collected calibration exports. Same outcome machinery, costs,
capacity replay and synchronized bootstrap as calibration_eval.
IS/OOS split at 2025-09-12; kill criteria in the registration doc.
Exploratory only - nothing here is promotable (see doc limits).
"""

from __future__ import annotations

import json
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
for p in (str(HERE.parent), str(HERE.parents[1] / "trading_engines/smc")):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402

import calibration_eval as ce  # noqa: E402
import smc_experimental as x  # noqa: E402
import sync_bootstrap as sb  # noqa: E402
from smc import displacement, parse_timestamp  # noqa: E402

ce.BOOTSTRAP_DRAWS = 2000
SPLIT = datetime(2025, 9, 12, tzinfo=timezone.utc)
SYNTH_DIR = ce.REPO.parents[1] / "SMC-LONG-HISTORY" / "PRE-FNCPT-002-synth-explore"
CALIB_DIR = ce.REPO.parents[1] / "SMC-LONG-HISTORY" / "PRE-FNCPT-002-calibration"
JUMPS = ["Jump 10 Index", "Jump 25 Index", "Jump 50 Index",
         "Jump 75 Index", "Jump 100 Index"]
SYNTH17 = JUMPS[:4] + ["Jump 100 Index",
    "Ladder Volatility Down Index", "Ladder Volatility Up Index",
    "Volatility 10 Index", "Volatility 10 (1s) Index",
    "Volatility 25 Index", "Volatility 25 (1s) Index",
    "Volatility 50 Index", "Volatility 50 (1s) Index",
    "Volatility 75 Index", "Volatility 75 (1s) Index",
    "Volatility 100 Index", "Volatility 100 (1s) Index"]
# de-dup keep order (Jump 100 listed once via first slice guard below)
_seen = set()
SYNTH17 = [s for s in SYNTH17 if not (s in _seen or _seen.add(s))]
GROUPS = {
    "SYNTH": [(SYNTH_DIR, s) for s in SYNTH17],
    "FOREX": [(CALIB_DIR, "EURUSD"), (CALIB_DIR, "GBPUSD")],
    "XAU": [(CALIB_DIR, "XAUUSD")],
    "JUMP": [(SYNTH_DIR, s) for s in JUMPS],
}


def sig_disp_cont(m15, h1b):
    atr = x.atr_series(m15)
    out = []
    for d in displacement(m15):
        c = m15[d]
        if c.close == c.open:
            continue
        direction = +1 if c.close > c.open else -1
        want = "bullish" if direction > 0 else "bearish"
        extreme = c.high if direction > 0 else c.low
        for j in range(d + 1, min(d + 4, len(m15))):
            beyond = m15[j].close > extreme if direction > 0 else m15[j].close < extreme
            if not beyond:
                continue
            if atr[j] is None or h1b.at(x._close_ts(m15, j)) != want:
                continue
            stop = (c.low - x.STOP_BUFFER_ATR * atr[j]) if direction > 0 \
                else (c.high + x.STOP_BUFFER_ATR * atr[j])
            out.append(x.Signal("A", c.symbol, j, direction, stop, f"disp@{d}"))
            break
    return out


def _h1_entry_idx(m15_times, close_ts):
    import bisect
    return bisect.bisect_left(m15_times, close_ts)


def trades_brk_retest(symbol, h1, m15, med, point):
    atr_h1 = x.atr_series(h1)
    m15_times = [parse_timestamp(c.timestamp) for c in m15]
    trades = []
    t = 20
    while t < len(h1):
        c = h1[t]
        prior = h1[t - 20:t]
        long = c.close > max(p.high for p in prior)
        short = c.close < min(p.low for p in prior)
        if not (long or short) or atr_h1[t] is None:
            t += 1
            continue
        level = max(p.high for p in prior) if long else min(p.low for p in prior)
        buf = x.STOP_BUFFER_ATR * atr_h1[t]
        used = False
        for u in range(t + 1, min(t + 11, len(h1))):
            b = h1[u]
            if long:
                if b.close < level - buf:
                    break
                if b.low <= level and b.close >= level - buf:
                    idx = _h1_entry_idx(m15_times, parse_timestamp(b.timestamp) + timedelta(hours=1))
                    stop = level - buf
                    tr = ce.benchmark_trade(m15, med, point, idx, +1, b.close, stop)
                    if tr:
                        tr["detector"] = "B"
                        tr["object_id"] = f"retest@{t}->{u}"
                        trades.append(tr)
                    used = True
                    break
            else:
                if b.close > level + buf:
                    break
                if b.high >= level and b.close <= level + buf:
                    idx = _h1_entry_idx(m15_times, parse_timestamp(b.timestamp) + timedelta(hours=1))
                    stop = level + buf
                    tr = ce.benchmark_trade(m15, med, point, idx, -1, b.close, stop)
                    if tr:
                        tr["detector"] = "B"
                        tr["object_id"] = f"retest@{t}->{u}"
                        trades.append(tr)
                    used = True
                    break
        t = (u + 1) if used else t + 1
    return trades


def trades_squeeze(symbol, h1, m15, med, point):
    atr_h1 = x.atr_series(h1)
    ranges = [c.high - c.low for c in h1]
    m15_times = [parse_timestamp(c.timestamp) for c in m15]
    trades = []
    t = 20
    while t < len(h1):
        recent = ranges[t - 6:t + 1]
        med20 = statistics.median(ranges[t - 20:t])
        if not (ranges[t] == min(recent) and med20 > 0 and ranges[t] < 0.7 * med20):
            t += 1
            continue
        triggered = False
        for u in range(t + 1, min(t + 6, len(h1))):
            b = h1[u]
            if b.close > h1[t].high:
                direction, stop = +1, h1[t].low - x.STOP_BUFFER_ATR * (atr_h1[u] or 0.0)
            elif b.close < h1[t].low:
                direction, stop = -1, h1[t].high + x.STOP_BUFFER_ATR * (atr_h1[u] or 0.0)
            else:
                continue
            idx = _h1_entry_idx(m15_times, parse_timestamp(b.timestamp) + timedelta(hours=1))
            tr = ce.benchmark_trade(m15, med, point, idx, direction, b.close, stop)
            if tr:
                tr["detector"] = "C"
                tr["object_id"] = f"squeeze@{t}->{u}"
                trades.append(tr)
            triggered = True
            t = u
            break
        if not triggered:
            t += 1
    return trades


def sig_jump_drift(m15):
    atr = x.atr_series(m15)
    out = []
    for j, c in enumerate(m15):
        a = atr[j]
        if a is None or a <= 0 or c.close == c.open:
            continue
        if (c.high - c.low) > 3.0 * a:
            direction = +1 if c.close > c.open else -1
            stop = (c.low - x.STOP_BUFFER_ATR * a) if direction > 0 \
                else (c.high + x.STOP_BUFFER_ATR * a)
            out.append(x.Signal("D", c.symbol, j, direction, stop, f"jump@{j}"))
    return out


def stats_for(trades):
    if not trades:
        return {"n": 0, "mean": 0.0, "lb_alpha": None, "status": "REJECTED"}
    rep = sb.replay_portfolio(trades)
    accepted = rep["accepted"]
    boot = ce.bootstrap_lb(accepted) if accepted else None
    mean_r = float(np.mean([t["net_r"] for t in accepted])) if accepted else 0.0
    return {
        "n_accepted": len(accepted), "n_refused": rep["n_refused"],
        "mean_net_r": mean_r,
        "lb_alpha": boot["lb_alpha"] if boot else None,
        "win_rate": (sum(1 for t in accepted if t["net_r"] > 0) / len(accepted)) if accepted else 0.0,
        "drawdown_r": rep["realized_drawdown_r"],
    }


def main() -> int:
    catalogs = {}
    for coll in (SYNTH_DIR, CALIB_DIR):
        raw = json.loads((coll / "catalog.json").read_text(encoding="utf-8"))
        catalogs[coll] = raw.get("catalog", raw)
    cache = {}

    def load(coll, symbol):
        key = (str(coll), symbol)
        if key not in cache:
            m15, spreads = ce.load_candles(coll, symbol, "M15")
            h1, _ = ce.load_candles(coll, symbol, "H1")
            point = float(catalogs[coll][symbol]["point"])
            cache[key] = (m15, h1, point,
                          float(statistics.median(spreads)) if spreads else 0.0)
        return cache[key]

    results = {}
    for group, members in GROUPS.items():
        pooled = {"A": [], "B": [], "C": [], "D": []}
        for coll, symbol in members:
            m15, h1, point, med = load(coll, symbol)
            atr = x.atr_series(m15)
            h1b = ce.LazyBias(h1, "H1")
            funnel = {k: 0 for k in ("no_next_bar", "no_atr",
                                     "annulled_h3_entry_bar",
                                     "excluded_small_stop",
                                     "excluded_cost_guard", "bad_geometry")}
            for sig in sig_disp_cont(m15, h1b):
                t = ce.outcome_trade(m15, med, point, atr, sig, funnel)
                if t:
                    pooled["A"].append(t)
            pooled["B"] += trades_brk_retest(symbol, h1, m15, med, point)
            pooled["C"] += trades_squeeze(symbol, h1, m15, med, point)
            if group == "JUMP" or symbol.startswith("Jump "):
                for sig in sig_jump_drift(m15):
                    t = ce.outcome_trade(m15, med, point, atr, sig, funnel)
                    if t:
                        pooled["D"].append(t)
        results[group] = {}
        for hyp, trades in pooled.items():
            if hyp == "D" and group not in ("JUMP", "SYNTH"):
                continue
            is_tr = [t for t in trades if t["entry_utc"] < SPLIT]
            oos_tr = [t for t in trades if t["entry_utc"] >= SPLIT]
            s_is, s_oos, s_full = stats_for(is_tr), stats_for(oos_tr), stats_for(trades)
            alive = (s_oos["mean_net_r"] > 0 and (s_oos["lb_alpha"] or -1) > 0
                     and s_is["mean_net_r"] > 0 and s_oos.get("n_accepted", 0) >= 100)
            verdict = "PURSUE" if alive else (
                "PARK" if s_full["mean_net_r"] > 0 else "REJECT")
            results[group][hyp] = {
                "verdict": verdict, "is": s_is, "oos": s_oos, "full": s_full,
            }
            print(group, hyp, verdict,
                  "IS", round(s_is["mean_net_r"], 3), s_is.get("n_accepted", 0),
                  "| OOS", round(s_oos["mean_net_r"], 3),
                  round(s_oos["lb_alpha"], 3) if s_oos["lb_alpha"] is not None else None,
                  s_oos.get("n_accepted", 0), flush=True)
    out = SYNTH_DIR / "own_strategies_report_v1.json"
    out.write_text(json.dumps({
        "kind": "EXPLORATORY own-strategy screening (pre-registered FQI-002-OWN-STRATEGIES.md)",
        "split_utc": "2025-09-12", "bootstrap_draws": ce.BOOTSTRAP_DRAWS,
        "groups": list(GROUPS), "results": results,
    }, indent=1, default=str), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
