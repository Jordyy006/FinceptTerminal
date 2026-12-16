#!/usr/bin/env python3
"""Candidates E-J screening (pre-registered in FQI-002-CANDIDATES-EJ.md).

G H3-EXT (raw + session filter 13<=UTC hour<17), E LIQ-SWEEP fade (H1),
H REGIME-GATE legs (Bollinger MR in low-vol regime / Donchian in
high-vol), I(a) turn-of-month daily (descriptive, park by power),
J GAP-FADE XAU weekend (descriptive, park by power).
F XS-CARRY-MOM: not run (basket missing + underpowered, see doc).
Same outcome machinery/costs/bootstrap (2000 draws) as calibration_eval.
Exploratory only: outside frozen N=6, nothing promotable.
"""

from __future__ import annotations

import bisect
import json
import statistics
import sys
from collections import defaultdict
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
from smc import parse_timestamp, swing_points  # noqa: E402

ce.BOOTSTRAP_DRAWS = 2000
SPLIT = datetime(2025, 9, 12, tzinfo=timezone.utc)
CALIB = ce.REPO.parents[1] / "SMC-LONG-HISTORY" / "PRE-FNCPT-002-calibration"
FXSYMS = ["EURUSD", "GBPUSD"]
FUNNEL_KEYS = ("no_next_bar", "no_atr", "annulled_h3_entry_bar",
               "excluded_small_stop", "excluded_cost_guard", "bad_geometry")


def load(symbol):
    m15, spreads = ce.load_candles(CALIB, symbol, "M15")
    h1, _ = ce.load_candles(CALIB, symbol, "H1")
    h4, _ = ce.load_candles(CALIB, symbol, "H4")
    raw = json.loads((CALIB / "catalog.json").read_text(encoding="utf-8"))
    catalog = raw.get("catalog", raw)
    return m15, h1, h4, float(catalog[symbol]["point"]), \
        float(statistics.median(spreads)) if spreads else 0.0


def stats_for(trades):
    if not trades:
        return {"n_accepted": 0, "mean_net_r": 0.0, "lb_alpha": None}
    rep = sb.replay_portfolio(trades)
    accepted = rep["accepted"]
    boot = ce.bootstrap_lb(accepted) if accepted else None
    return {
        "n_accepted": len(accepted), "n_refused": rep["n_refused"],
        "mean_net_r": float(np.mean([t["net_r"] for t in accepted])) if accepted else 0.0,
        "lb_alpha": boot["lb_alpha"] if boot else None,
        "win_rate": (sum(1 for t in accepted if t["net_r"] > 0) / len(accepted)) if accepted else 0.0,
        "drawdown_r": rep["realized_drawdown_r"],
    }


def judge(is_s, oos_s, full_s):
    alive = (oos_s["mean_net_r"] > 0 and (oos_s["lb_alpha"] or -1) > 0
             and is_s["mean_net_r"] > 0 and oos_s.get("n_accepted", 0) >= 100)
    if alive:
        return "PURSUE"
    return "PARK" if full_s["mean_net_r"] > 0 else "REJECT"


def evaluate(trades):
    is_tr = [t for t in trades if t["entry_utc"] < SPLIT]
    oos_tr = [t for t in trades if t["entry_utc"] >= SPLIT]
    s_is, s_oos, s_full = stats_for(is_tr), stats_for(oos_tr), stats_for(trades)
    return {"verdict": judge(s_is, s_oos, s_full),
            "is": s_is, "oos": s_oos, "full": s_full}


# ---------------- G: H3 raw / session ----------------

def g_trades(symbol):
    m15, h1, h4, point, med = load(symbol)
    atr = x.atr_series(m15)
    funnel = {k: 0 for k in FUNNEL_KEYS}
    sigs = x.detect_h3(m15, ce.LazyBias(h1, "H1"), ce.LazyBias(h4, "H4"))
    raw, sess = [], []
    for sig in sigs:
        t = ce.outcome_trade(m15, med, point, atr, sig, funnel)
        if not t:
            continue
        raw.append(t)
        hour = parse_timestamp(m15[sig.signal_index].timestamp).hour
        if 13 <= hour < 17:
            sess.append(t)
    return raw, sess


# ---------------- E: LIQ-SWEEP fade (H1) ----------------

def e_trades(symbol):
    m15, h1, _h4, point, med = load(symbol)
    atr = x.atr_series(h1)
    swings = swing_points(h1)
    m15_times = [parse_timestamp(c.timestamp) for c in m15]
    trades = []
    used_high, used_low = set(), set()
    for t in range(len(h1)):
        if atr[t] is None:
            continue
        c = h1[t]
        close_ts = parse_timestamp(c.timestamp) + timedelta(hours=1)
        entry_idx = bisect.bisect_left(m15_times, close_ts)
        highs = [s for s in swings if s.kind in ("HH", "LH") and s.index <= t - 2]
        if highs:
            s = highs[-1]
            if (s.index not in used_high and c.high > s.price
                    and c.close <= s.price
                    and (c.high - s.price) >= 0.10 * atr[t]):
                used_high.add(s.index)
                tr = ce.benchmark_trade(m15, med, point, entry_idx, -1,
                                        c.close, c.high + 0.25 * atr[t])
                if tr:
                    tr["detector"] = "E"
                    tr["object_id"] = f"sweep-high@{s.index}->{t}"
                    trades.append(tr)
        lows = [s for s in swings if s.kind in ("HL", "LL") and s.index <= t - 2]
        if lows:
            s = lows[-1]
            if (s.index not in used_low and c.low < s.price
                    and c.close >= s.price
                    and (s.price - c.low) >= 0.10 * atr[t]):
                used_low.add(s.index)
                tr = ce.benchmark_trade(m15, med, point, entry_idx, +1,
                                        c.close, c.low - 0.25 * atr[t])
                if tr:
                    tr["detector"] = "E"
                    tr["object_id"] = f"sweep-low@{s.index}->{t}"
                    trades.append(tr)
    return trades


# ---------------- H: regime legs ----------------

def regime_pct_series(h1):
    atr = x.atr_series(h1)
    out = []
    for t in range(len(h1)):
        if atr[t] is None:
            out.append(None)
            continue
        window = [v for v in atr[max(0, t - 119):t + 1] if v is not None]
        out.append(sum(1 for v in window if v <= atr[t]) / len(window) if window else None)
    return out


def h_trades(symbol):
    m15, h1, _h4, point, med = load(symbol)
    atr_m15 = x.atr_series(m15)
    atr_h1 = x.atr_series(h1)
    pct = regime_pct_series(h1)
    h1_close_times = [parse_timestamp(c.timestamp) + timedelta(hours=1) for c in h1]

    def pct_at(ts):
        j = bisect.bisect_right(h1_close_times, ts) - 1
        return pct[j] if j >= 0 else None

    def x_close_ts(i):
        return parse_timestamp(m15[i].timestamp) + timedelta(minutes=15)

    # MR leg: Bollinger re-entry (S7 rules) in low regime
    import strategy_explore as se
    funnel = {k: 0 for k in FUNNEL_KEYS}
    mr = []
    for sig in se.sig_bollinger(m15):
        p = pct_at(x_close_ts(sig.signal_index))
        if p is None or p > 0.5:
            continue
        t = ce.outcome_trade(m15, med, point, atr_m15, sig, funnel)
        if t:
            mr.append(t)
    # Trend leg: Donchian-20 breakout (S6 rules) in high regime
    trend = []
    m15_times = [parse_timestamp(c.timestamp) for c in m15]
    for t in range(20, len(h1)):
        c = h1[t]
        prior = h1[t - 20:t]
        if c.close > max(q.high for q in prior):
            direction = +1
        elif c.close < min(q.low for q in prior):
            direction = -1
        else:
            continue
        if atr_h1[t] is None or pct[t] is None or pct[t] <= 0.5:
            continue
        close_ts = parse_timestamp(c.timestamp) + timedelta(hours=1)
        idx = bisect.bisect_left(m15_times, close_ts)
        tr = ce.benchmark_trade(m15, med, point, idx, direction, c.close,
                                c.close - direction * atr_h1[t])
        if tr:
            tr["detector"] = "H-TREND"
            tr["object_id"] = f"donchian20-hiregime@{t}"
            trend.append(tr)
    return mr, trend


# ---------------- I(a): turn-of-month daily (descriptive) ----------------

def tom_episodes(symbol):
    m15, _h1, _h4, point, med = load(symbol)
    by_day = {}
    for c in m15:
        by_day.setdefault(c.timestamp[:10], []).append(c)
    days = sorted(by_day)
    months = sorted({d[:7] for d in days})
    episodes = []
    spread_pct = med * point
    for m in months:
        mdays = [d for d in days if d[:7] == m]
        if len(mdays) < 4:
            continue
        window = mdays[-2:]
        nxt = [d for d in days if d[:7] > m]
        if not nxt:
            continue
        nm = nxt[0]
        ndays = [d for d in days if d[:7] == nm][:2]
        window += ndays
        first_open = by_day[window[0]][0].open
        last_close = by_day[window[-1]][-1].close
        net = (last_close - first_open) / first_open \
            - 2.0 * spread_pct / first_open
        episodes.append({"month": m, "days": window, "net_return": net})
    return episodes


# ---------------- J: GAP-FADE XAU (descriptive) ----------------

def gap_fade_xau():
    m15, _h1, _h4, point, med = load("XAUUSD")
    by_day = {}
    for c in m15:
        by_day.setdefault(c.timestamp[:10], []).append(c)
    days = sorted(by_day)
    daily_closes = [by_day[d][-1].close for d in days]
    atr_d = x.atr_series([type("D", (), {
        "open": by_day[d][0].open, "high": max(c.high for c in by_day[d]),
        "low": min(c.low for c in by_day[d]), "close": by_day[d][-1].close})()
        for d in days])
    atr_m15 = x.atr_series(m15)
    idx_by_day0 = {}
    pos = 0
    for d in days:
        idx_by_day0[d] = pos
        pos += len(by_day[d])
    trades = []
    for i in range(1, len(days)):
        if datetime.fromisoformat(days[i]).weekday() != 0:  # Mondays only
            continue
        if atr_d[i - 1] is None:
            continue
        fri_close = by_day[days[i - 1]][-1].close
        mon_open = by_day[days[i]][0].open
        gap = mon_open - fri_close
        if abs(gap) <= 0.3 * atr_d[i - 1]:
            continue
        direction = -1 if gap > 0 else +1
        entry_idx = idx_by_day0[days[i]]
        a = atr_m15[entry_idx]
        if a is None:
            continue
        stop = fri_close - direction * 0.25 * a if direction > 0 else fri_close + 0.25 * a
        # stop beyond Friday close on the fade side:
        stop = fri_close + (0.25 * a if direction < 0 else -0.25 * a)
        tr = ce.benchmark_trade(m15, med, point, entry_idx, direction,
                                mon_open, stop)
        if tr:
            tr["detector"] = "J"
            tr["object_id"] = f"gap@{days[i]}"
            trades.append(tr)
    return trades


def main() -> int:
    results = {}
    # G
    g_fx_raw, g_fx_sess, g_x_raw, g_x_sess = [], [], [], []
    for s in FXSYMS:
        r_, s_ = g_trades(s)
        g_fx_raw += r_
        g_fx_sess += s_
    xr, xs = g_trades("XAUUSD")
    g_x_raw, g_x_sess = xr, xs
    results["G_raw_FX"] = evaluate(g_fx_raw)
    results["G_session_FX"] = evaluate(g_fx_sess)
    results["G_raw_XAU"] = evaluate(g_x_raw)
    results["G_session_XAU"] = evaluate(g_x_sess)
    for k in ("G_raw_FX", "G_session_FX", "G_raw_XAU", "G_session_XAU"):
        v = results[k]
        print(k, v["verdict"], "IS", round(v["is"]["mean_net_r"], 3),
              v["is"].get("n_accepted", 0), "| OOS", round(v["oos"]["mean_net_r"], 3),
              (round(v["oos"]["lb_alpha"], 3) if v["oos"]["lb_alpha"] is not None else None),
              v["oos"].get("n_accepted", 0), flush=True)
    # E
    e_fx, e_x = [], e_trades("XAUUSD")
    for s in FXSYMS:
        e_fx += e_trades(s)
    results["E_FX"] = evaluate(e_fx)
    results["E_XAU"] = evaluate(e_x)
    for k in ("E_FX", "E_XAU"):
        v = results[k]
        print(k, v["verdict"], "IS", round(v["is"]["mean_net_r"], 3),
              v["is"].get("n_accepted", 0), "| OOS", round(v["oos"]["mean_net_r"], 3),
              (round(v["oos"]["lb_alpha"], 3) if v["oos"]["lb_alpha"] is not None else None),
              v["oos"].get("n_accepted", 0), flush=True)
    # H legs (primary pooled FX+XAU)
    h_mr_all, h_tr_all = [], []
    h_mr_fx, h_tr_fx = [], []
    for s in FXSYMS + ["XAUUSD"]:
        mr, tr_ = h_trades(s)
        h_mr_all += mr
        h_tr_all += tr_
        if s in FXSYMS:
            h_mr_fx += mr
            h_tr_fx += tr_
    results["H_MR_ALL"] = evaluate(h_mr_all)
    results["H_TREND_ALL"] = evaluate(h_tr_all)
    results["H_MR_FX"] = evaluate(h_mr_fx)
    results["H_TREND_FX"] = evaluate(h_tr_fx)
    for k in ("H_MR_ALL", "H_TREND_ALL", "H_MR_FX", "H_TREND_FX"):
        v = results[k]
        print(k, v["verdict"], "IS", round(v["is"]["mean_net_r"], 3),
              v["is"].get("n_accepted", 0), "| OOS", round(v["oos"]["mean_net_r"], 3),
              (round(v["oos"]["lb_alpha"], 3) if v["oos"]["lb_alpha"] is not None else None),
              v["oos"].get("n_accepted", 0), flush=True)
    # I(a) descriptive TOM
    eps = []
    for s in FXSYMS:
        eps += tom_episodes(s)
    results["I_TOM_FX_descriptive"] = {
        "classification": "PARK (pre-registered: n<100 by construction)",
        "n_episodes_pooled": len(eps),
        "mean_net_return_per_episode": float(np.mean([e["net_return"] for e in eps])) if eps else 0.0,
        "episodes": eps,
    }
    print("I_TOM_FX descriptive episodes", len(eps),
          "mean", results["I_TOM_FX_descriptive"]["mean_net_return_per_episode"], flush=True)
    # J descriptive
    j_trades = gap_fade_xau()
    results["J_GAPFADE_XAU_descriptive"] = {
        "classification": "PARK (pre-registered: rare events)",
        "n_events": len(j_trades),
        "mean_net_r": float(np.mean([t["net_r"] for t in j_trades])) if j_trades else 0.0,
        "eval": evaluate(j_trades) if j_trades else None,
    }
    print("J_GAPFADE_XAU descriptive n", len(j_trades),
          "mean", results["J_GAPFADE_XAU_descriptive"]["mean_net_r"], flush=True)
    results["F_XSCARRY"] = {"classification": "PARK (not run: basket incomplete, n_rebalances~26<100)"}
    out = CALIB / "candidates_ej_report_v1.json"
    out.write_text(json.dumps({
        "kind": "EXPLORATORY candidates E-J (pre-registered FQI-002-CANDIDATES-EJ.md)",
        "bootstrap_draws": ce.BOOTSTRAP_DRAWS, "results": results,
    }, indent=1, default=str), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
