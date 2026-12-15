#!/usr/bin/env python3
"""Power sensitivity for PRE-FNCPT-002 (closed form, no market data).

Base N from power_calc geometry, then inflated by:
- temporal dependence: effective factor (1+rho_t)/(1-rho_t) for an AR(1)-like
  autocorrelation rho_t of trade outcomes;
- cross-instrument dependence: for K instruments with average pairwise
  correlation rho_x of block outcomes, variance inflation
  1 + (K-1)*rho_x applied to the per-instrument contribution
  (planning approximation, to be replaced by the synchronized bootstrap
  once calibration residuals exist).
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from power_calc import Z, n_required, sigma_r  # noqa: E402


def adjusted_n(delta, alpha, power, p_win, rho_t=0.0, k_instruments=1, rho_x=0.0):
    base = n_required(delta, alpha, power, p_win)
    temporal = (1.0 + rho_t) / max(1.0 - rho_t, 1e-9) if rho_t else 1.0
    cross = 1.0 + max(k_instruments - 1, 0) * rho_x
    return int(math.ceil(base * temporal * cross)), base


def _selftest() -> int:
    failures = 0

    def check(name, ok):
        nonlocal failures
        print(("PASS " if ok else "FAIL ") + name)
        failures += 0 if ok else 1

    base = n_required(0.10, 0.01, 0.80, 1 / 3)
    adj, raw = adjusted_n(0.10, 0.01, 0.80, 1 / 3)
    check("no dependence = base N", adj == raw == base)
    adj_t, _ = adjusted_n(0.10, 0.01, 0.80, 1 / 3, rho_t=0.2)
    check("temporal rho=0.2 inflates by 1.5x", abs(adj_t / base - 1.5) < 0.02)
    adj_x, _ = adjusted_n(0.10, 0.01, 0.80, 1 / 3, k_instruments=7, rho_x=0.1)
    check("cross rho=0.1 K=7 inflates by 1.6x", abs(adj_x / base - 1.6) < 0.02)
    adj6, _ = adjusted_n(0.10, 0.05 / 6, 0.80, 1 / 3) if False else (0, 0)
    # alpha for N=6 is not in Z table: handled by caller passing alpha key via table extension below
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


Z[0.05 / 6] = 2.393979


def table():
    print("delta  alpha   power  p_win  sigma   N_base  N(rho_t=.2)  N(K=7,rho_x=.1)")
    for delta in (0.05, 0.10, 0.15, 0.20):
        for alpha, label in ((0.01, "0.01"), (0.025, "0.025")):
            for power in (0.80, 0.90):
                for p in (0.25, 1 / 3, 0.40):
                    base = n_required(delta, alpha, power, p)
                    at, _ = adjusted_n(delta, alpha, power, p, rho_t=0.2)
                    ax, _ = adjusted_n(delta, alpha, power, p, k_instruments=7, rho_x=0.1)
                    print(f"{delta:.2f}  {label}  {power:.0%}  {p:.3f}  {sigma_r(p):.3f}  {base}  {at}  {ax}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--table":
        table()
        raise SystemExit(0)
    raise SystemExit(_selftest())
