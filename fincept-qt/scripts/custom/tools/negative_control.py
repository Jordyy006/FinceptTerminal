#!/usr/bin/env python3
"""Negative control for the PRE-FNCPT-002 harness (FQI-002-09, Lot A).

Generator: exact 1-minute random walks aggregated to M15/H1/H4 and
written in the collector CSV format, then the chosen harness module
(fixed calibration_eval, or a pre-fix copy) is run unchanged on them.

  arithmetic walk: p_t = p_{t-1} + sigma * z   (martingale, constant
                   absolute vol; reference-style)
  geometric walk:  p_t = p_{t-1} * exp(sigma_g * z)  (constant % vol)

A causal detector can only lose what costs take on such data: any
detector whose bootstrap lower bound clears 0 has found a leak, not an
edge. Usage:

  python negative_control.py --module <path.py|name> --out <json> \
      [--seeds 2,3,...] [--walk arith|geom|both] [--spreads 0,0.02,0.10] \
      [--symbols 3] [--bars 3000] [--draws 2000]
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve()
TOOLS = HERE.parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS.parent / "trading_engines" / "smc"))

MINUTES_PER_YEAR = 365 * 24 * 60
ANN_VOL = 0.75
PRICE0 = 1_000_000.0
ARITH_STEP = 103.4      # per-minute absolute step (reference scale)
POINT = 0.01
START = datetime(2025, 7, 12, tzinfo=timezone.utc)


def sim_symbol(rng, bars15, walk):
    steps = bars15 * 15
    if walk == "arith":
        inc = rng.normal(0.0, ARITH_STEP, steps)
        prices = np.concatenate([[PRICE0], PRICE0 + np.cumsum(inc)])
    else:
        sigma_g = ANN_VOL * np.sqrt(1.0 / MINUTES_PER_YEAR)
        log_steps = rng.normal(0.0, sigma_g, steps)
        prices = PRICE0 * np.exp(np.concatenate([[0.0], np.cumsum(log_steps)]))
    rows = []
    for b in range(bars15):
        seg = prices[b * 15:(b * 15) + 16]
        rows.append((seg[0], seg.max(), seg.min(), seg[-1]))
    return np.array(rows)


def aggregate(ohlc, n):
    out = []
    for i in range(0, len(ohlc) - n + 1, n):
        s = ohlc[i:i + n]
        out.append((s[0, 0], s[:, 1].max(), s[:, 2].min(), s[-1, 3]))
    return np.array(out)


def write_series(dirp, name, tf, start, minutes, ohlc, spread_pts):
    fn = dirp / f"{name.replace(' ', '_')}_{tf}.csv"
    with fn.open("w", newline="") as fh:
        import csv
        w = csv.writer(fh)
        w.writerow(["timestamp_utc", "open", "high", "low", "close",
                    "tick_volume", "spread_points", "real_volume", "is_closed"])
        t = start
        for o, h, l, c in ohlc:
            w.writerow([t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        f"{o:.2f}", f"{h:.2f}", f"{l:.2f}", f"{c:.2f}",
                        100, spread_pts, "", "true"])
            t += timedelta(minutes=minutes)


def load_module(spec: str):
    import importlib
    path = Path(spec)
    if not path.is_absolute():
        path = TOOLS / spec
    if not path.exists():
        return importlib.import_module(spec)
    mod_name = path.stem + f"_{abs(hash(path)) % 100000}"
    spec_obj = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec_obj)
    sys.modules[mod_name] = mod
    spec_obj.loader.exec_module(mod)
    return mod


def run_case(mod, seed, walk, spread_frac, symbols, bars, draws, root):
    rng = np.random.default_rng(seed)
    d = root / f"case_{mod.__name__}_{seed}_{walk}_{spread_frac}"
    d.mkdir(parents=True, exist_ok=True)
    names = [f"SIM{i}" for i in range(symbols)]
    catalog = {}
    for nm in names:
        m15 = sim_symbol(rng, bars, walk)
        atr = float(np.mean(m15[:, 1] - m15[:, 2]))
        spread_price = spread_frac * atr
        spread_pts = max(0, int(round(spread_price / POINT)))
        write_series(d, nm, "M15", START, 15, m15, spread_pts)
        write_series(d, nm, "H1", START, 60, aggregate(m15, 4), spread_pts)
        write_series(d, nm, "H4", START, 240, aggregate(m15, 16), spread_pts)
        catalog[nm] = {"point": POINT, "category": "fx_major",
                       "timeframes": ["M15", "H1", "H4"]}
    (d / "catalog.json").write_text(json.dumps({"catalog": catalog}),
                                   encoding="utf-8")
    (d / "manifest.json").write_text(json.dumps({"sim": True, "seed": seed}),
                                    encoding="utf-8")
    mod.COLLECTION_DIR = d
    mod.PERIMETERS = {"S": {"symbols": names, "delta": 0.10}}
    mod.REPORT_NAME = "negative_control_report.json"
    mod.RANDOM_TRADES_PER_SYMBOL = 200
    mod.BOOTSTRAP_DRAWS = draws
    buf = io.StringIO()
    t0 = time.time()
    with contextlib.redirect_stdout(buf):
        mod.main()
    rep = json.loads((d / mod.REPORT_NAME).read_text(encoding="utf-8"))
    per = rep["perimeters"]["S"]
    out = {"seed": seed, "walk": walk, "spread_frac": spread_frac,
           "seconds": round(time.time() - t0, 1),
           "detectors": {}, "benchmarks": {
               "random_mean_r": per.get("benchmark_random", {}).get("mean_net_r"),
               "trend_mean_r": per.get("benchmark_trend", {}).get("mean_net_r"),
           }}
    for det, e in per["detectors"].items():
        out["detectors"][det] = {
            "n": e["n_accepted"], "mean_net_r": e["mean_net_r"],
            "lb_alpha": (e["bootstrap"] or {}).get("lb_alpha"),
            "status": e["status"],
        }
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="calibration_eval.py")
    ap.add_argument("--seeds", default="1,2,3,4,5,6,7,8,9,10")
    ap.add_argument("--walk", default="both", choices=["arith", "geom", "both"])
    ap.add_argument("--spreads", default="0,0.02,0.10")
    ap.add_argument("--symbols", type=int, default=3)
    ap.add_argument("--bars", type=int, default=3000)
    ap.add_argument("--draws", type=int, default=2000)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    mod = load_module(a.module)
    root = Path(a.out).parent / "negative_control_data"
    seeds = [int(s) for s in a.seeds.split(",")]
    walks = ["arith", "geom"] if a.walk == "both" else [a.walk]
    spreads = [float(s) for s in a.spreads.split(",")]
    cases = []
    for seed in seeds:
        for walk in walks:
            for frac in spreads:
                case = run_case(mod, seed, walk, frac, a.symbols, a.bars,
                                a.draws, root)
                cases.append(case)
                h3 = case["detectors"].get("H3", {})
                print(f"seed={seed} walk={walk} spread={frac:.2f} "
                      f"H3 n={h3.get('n')} mean={h3.get('mean_net_r', 0):+.3f} "
                      f"lb={h3.get('lb_alpha')} status={h3.get('status')} "
                      f"({case['seconds']}s)", flush=True)
    agg = {}
    for det in ("H1", "H2", "H3"):
        means = [c["detectors"][det]["mean_net_r"] for c in cases
                 if det in c["detectors"] and c["detectors"][det]["n"]]
        lbs = [c["detectors"][det]["lb_alpha"] for c in cases
               if det in c["detectors"] and c["detectors"][det]["lb_alpha"] is not None]
        promising = sum(1 for c in cases
                        if c["detectors"].get(det, {}).get("status") == "PROMISING")
        if means:
            arr = np.array(means)
            agg[det] = {"cells": len(means), "mean": float(arr.mean()),
                        "se": float(arr.std(ddof=1) / np.sqrt(len(arr))) if len(arr) > 1 else None,
                        "min": float(arr.min()), "max": float(arr.max()),
                        "lb_positive_cells": sum(1 for v in lbs if v > 0),
                        "promising_cells": promising}
    Path(a.out).write_text(json.dumps({
        "module": a.module, "walk": a.walk, "seeds": seeds,
        "spreads": spreads, "symbols": a.symbols, "bars": a.bars,
        "draws": a.draws, "aggregate": agg, "cases": cases,
    }, indent=1), encoding="utf-8")
    print(json.dumps(agg, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
