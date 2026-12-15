#!/usr/bin/env python3
"""Closed-form power calculator for PRE-FNCPT-002 (no market data).

Standard deviation of per-trade R is DERIVED from the frozen geometry
(stop 1R, target 2R, time exit), not measured on data. For a trade that
hits target with probability p (net of time-exit approximation):
  outcomes: +2R with p, -1R with (1-p)  (time-exit mass folded into p)
  mean = 3p - 1 ; var = E[X^2] - mean^2 = (4p + (1-p)) - (3p-1)^2
Power uses the normal approximation for a one-sample mean test:
  N = ((z_{1-alpha} + z_{power}) * sigma / delta)^2
"""

from __future__ import annotations

import math

Z = {0.01: 2.3263478740408408, 0.025: 1.959963984540054}


def sigma_r(p_win: float) -> float:
    mean = 3.0 * p_win - 1.0
    ex2 = 4.0 * p_win + (1.0 - p_win)
    return math.sqrt(max(ex2 - mean * mean, 0.0))


def n_required(delta: float, alpha: float, power: float, p_win: float) -> int:
    z_alpha = Z[alpha]
    z_power = {0.80: 0.8416212335729143, 0.90: 1.2815515655446004}[power]
    sigma = sigma_r(p_win)
    return int(math.ceil(((z_alpha + z_power) * sigma / delta) ** 2))


def _selftest() -> int:
    failures = 0

    def check(name, ok):
        nonlocal failures
        print(("PASS " if ok else "FAIL ") + name)
        failures += 0 if ok else 1

    check("sigma at p=1/3 (zero edge)", abs(sigma_r(1 / 3) - math.sqrt(2)) < 1e-9)
    check("sigma at p=0.25", abs(sigma_r(0.25) - 1.299038105676658) < 1e-9)
    n = n_required(0.10, 0.01, 0.80, 1 / 3)
    check("N(delta=.10,a=.01,80%,p=1/3) in expected range", 1900 <= n <= 2100)
    check("larger alpha needs fewer trades",
          n_required(0.10, 0.025, 0.80, 1 / 3) < n)
    check("90% power needs more trades",
          n_required(0.10, 0.01, 0.90, 1 / 3) > n)
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())
