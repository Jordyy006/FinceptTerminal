#!/usr/bin/env python3
"""FQI-002-09 Lot E: descriptive properties of the synthetic generators.

Reads ONLY already-collected calibration exports (never the forward
validation tranche). Per symbol on closed M15 bars:

  - return autocorrelation at lags 1, 2, 5, 10 (SE ~ 1/sqrt(n));
  - variance ratio VR(q) for q = 2, 5, 10 with Lo-MacKinlay z
    (homoskedastic approximation);
  - |return| autocorrelation at lags 1, 5, 10 (volatility clustering);
  - high-volatility episode durations (ATR14 above its 75th pct);
  - jump inter-arrival for Jump-family symbols (range > 3 x ATR14).

Every test is Holm-corrected across the whole family and reports an
effect size, not just a p. All results are DESCRIPTIVE: they can seed a
future protocol on virgin data, they never justify a strategy fitted on
this already-contaminated window.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
TOOLS = HERE.parent
SMC = HERE.parents[1] / "trading_engines" / "smc"
for p in (str(TOOLS), str(SMC)):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402

import calibration_eval as ce  # noqa: E402
import smc_experimental as x  # noqa: E402

SYNTH = ce.REPO.parents[1] / "SMC-LONG-HISTORY" / "PRE-FNCPT-002-synth-explore"
CALIB = ce.REPO.parents[1] / "SMC-LONG-HISTORY" / "PRE-FNCPT-002-calibration"
JUMPS = ("Jump 10 Index", "Jump 25 Index", "Jump 50 Index",
         "Jump 75 Index", "Jump 100 Index")


def phi(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def two_sided_p(z):
    return 2.0 * (1.0 - phi(abs(z)))


def holm(pvals):
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    m = len(pvals)
    out = [1.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        adj = min(1.0, (m - rank) * pvals[i])
        running = max(running, adj)
        out[i] = running
    return out


def acf(series, lag):
    a = np.asarray(series)
    a = a - a.mean()
    denom = float((a * a).sum())
    if denom == 0:
        return 0.0
    return float((a[:-lag] * a[lag:]).sum() / denom)


def variance_ratio(rets, q):
    a = np.asarray(rets)
    n = len(a) // q
    if n < 10:
        return None, None
    agg = a[:n * q].reshape(n, q).sum(axis=1)
    var1 = float(a.var(ddof=1))
    if var1 == 0:
        return None, None
    vr = float(agg.var(ddof=1)) / (q * var1)
    z = (vr - 1.0) / math.sqrt(2.0 * (2 * q - 1) * (q - 1) / (3.0 * q * n))
    return vr, z


def run_episodes(atr, thresh):
    runs, cur = [], 0
    for v in atr:
        if v is None:
            continue
        if v > thresh:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    return runs


def main() -> int:
    symbols = []
    for coll, group in ((SYNTH, "synthetic_explore"), (CALIB, "calibration")):
        raw = json.loads((coll / "catalog.json").read_text(encoding="utf-8"))
        cat = raw.get("catalog", raw)
        for name in cat:
            symbols.append((coll, name, group))

    tests = []  # (symbol, metric, param, value, z, p, note)
    per_symbol = {}
    for coll, name, group in sorted(symbols, key=lambda s: s[1]):
        try:
            m15, _ = ce.load_candles(coll, name, "M15")
        except FileNotFoundError:
            per_symbol[name] = {"group": group, "bars": 0,
                                "skipped": "no M15 export in window (empty series)"}
            print(name, "SKIPPED (no data)", flush=True)
            continue
        closes = np.array([c.close for c in m15])
        if len(closes) < 100:
            per_symbol[name] = {"group": group, "bars": len(closes),
                                "skipped": "too short"}
            continue
        rets = np.diff(np.log(closes))
        n = len(rets)
        se = 1.0 / math.sqrt(n)
        atr = [a for a in x.atr_series(m15) if a is not None]
        entry = {"group": group, "bars": len(closes), "returns": n}
        for lag in (1, 2, 5, 10):
            rho = acf(rets, lag)
            z = rho / se
            tests.append((name, "ret_acf", lag, rho, z, two_sided_p(z), ""))
            entry[f"ret_acf_{lag}"] = round(rho, 4)
        for q in (2, 5, 10):
            vr, z = variance_ratio(rets, q)
            if vr is not None:
                tests.append((name, "var_ratio", q, vr, z, two_sided_p(z), ""))
                entry[f"vr_{q}"] = round(vr, 4)
        for lag in (1, 5, 10):
            rho = acf(np.abs(rets), lag)
            z = rho / se
            tests.append((name, "abs_acf", lag, rho, z, two_sided_p(z), ""))
            entry[f"abs_acf_{lag}"] = round(rho, 4)
        arr = np.array(atr)
        thresh = float(np.percentile(arr, 75))
        runs = run_episodes(list(x.atr_series(m15)), thresh)
        entry["vol_episodes"] = len(runs)
        entry["vol_episode_median_bars"] = (
            float(np.median(runs)) if runs else None)
        if name in JUMPS:
            idx = [i for i, a in enumerate(x.atr_series(m15))
                   if a is not None and (m15[i].high - m15[i].low) > 3.0 * a]
            gaps = np.diff(idx) if len(idx) > 1 else []
            entry["jump_events"] = len(idx)
            entry["jump_gap_median_bars"] = (
                float(np.median(gaps)) if len(gaps) else None)
            entry["jump_gap_mean_bars"] = (
                float(np.mean(gaps)) if len(gaps) else None)
        per_symbol[name] = entry
        print(name, {k: entry[k] for k in list(entry)[:6]}, flush=True)

    pvals = [t[5] for t in tests]
    adj = holm(pvals)
    family = []
    for (sym, metric, param, val, z, p, _note), ap in zip(tests, adj):
        family.append({"symbol": sym, "metric": metric, "param": param,
                       "effect": round(val, 4), "z": round(z, 2),
                       "p": round(p, 5), "p_holm": round(ap, 5),
                       "signif_holm": ap < 0.05})
    sig = [f for f in family if f["signif_holm"]]
    out = {
        "kind": "DESCRIPTIVE generator properties (Lot E); no strategy",
        "symbols": per_symbol, "tests_total": len(family),
        "tests_significant_holm": len(sig),
        "holm_family": family,
        "note": "Any structure here seeds a FUTURE protocol on virgin data; "
                "nothing is fitted or tested as a strategy on this window.",
    }
    path = SYNTH / "generator_properties_v1.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("wrote", path, "| tests", len(family), "| Holm-significant", len(sig))
    for f in sig[:40]:
        print("SIG", f["symbol"], f["metric"], f["param"], "effect", f["effect"],
              "holm", f["p_holm"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
