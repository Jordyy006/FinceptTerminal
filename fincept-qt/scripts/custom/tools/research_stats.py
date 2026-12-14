#!/usr/bin/env python3
"""Statistical layer of the PRE-FNCPT-001 harness (synthetic tests only).

No market data is read here. Validation stays closed until this layer passes
and is reviewed.

R is defined once: R = price move / |entry - stop|. Money never comes from a
percentage chosen here: it is R x risk_amount from the risk file entered at run
time (PRE-FNCPT-001 section 9).

CONVENTION is frozen before the single validation read. Changing it after
seeing the validation is p-hacking.
"""

from __future__ import annotations

import random
import statistics

CONVENTION = {
    "test": "one-sided lower bound",   # mean R > 0
    "family_alpha": 0.05,
    "declared_tests": 2,               # pooled synthetic, pooled real
    "block": 20,                      # = trade horizon, keeps dependence
    "resamples": 10000,
    "seed": 20261212,
    "noise_percentile": 0.95,
    "min_trades": 100,
    "drawdown_limit_r": None,          # comes from the risk file, never from code
}


def bonferroni_alpha(family_alpha: float = CONVENTION["family_alpha"],
                     tests: int = CONVENTION["declared_tests"]) -> float:
    """The multiplicity correction is APPLIED, not just declared."""
    if tests < 1:
        raise ValueError("tests must be >= 1")
    return family_alpha / tests


def trade_outcome(entry: float, stop: float, target: float,
                  bars: list[tuple[float, float, float, float]],
                  side: str = "long") -> float:
    """Trade result in R. Stop first inside a bar; a gap fills at the open."""
    risk = abs(entry - stop)
    if risk <= 0:
        raise ValueError("stop must differ from entry")
    for open_, high, low, close in bars:
        if side == "long":
            if open_ <= stop:
                return (open_ - entry) / risk
            if low <= stop:
                return -1.0
            if high >= target:
                return (target - entry) / risk
        else:
            if open_ >= stop:
                return (entry - open_) / risk
            if high >= stop:
                return -1.0
            if low <= target:
                return (entry - target) / risk
    last = bars[-1][3] if bars else entry
    return ((last - entry) if side == "long" else (entry - last)) / risk


def net_r(gross_r: float, risk: float, spread: float,
          slippage_side: float, commission_r: float = 0.0, swap_r: float = 0.0) -> float:
    """Costs in R: one spread round trip, slippage per side, commission, swap."""
    if risk <= 0:
        raise ValueError("risk must be positive")
    return gross_r - (spread + 2 * slippage_side) / risk - commission_r - swap_r


def block_bootstrap_ci(values: list[float], block: int = CONVENTION["block"],
                       resamples: int = CONVENTION["resamples"],
                       seed: int = CONVENTION["seed"],
                       level: float = 0.95) -> tuple[float, float]:
    n = len(values)
    if n == 0:
        return (0.0, 0.0)
    block = max(1, min(block, n))
    rng = random.Random(seed)
    means = []
    for _ in range(resamples):
        sample = []
        while len(sample) < n:
            start = rng.randrange(n)
            sample.extend(values[(start + step) % n] for step in range(block))
        means.append(sum(sample[:n]) / n)
    means.sort()
    low = means[int((1 - level) / 2 * resamples)]
    high = means[int((1 + level) / 2 * resamples) - 1]
    return (low, high)


def lower_bound(values: list[float], alpha: float = bonferroni_alpha()) -> float:
    """One-sided lower bound at 1 - alpha (the multiplicity-corrected level)."""
    return block_bootstrap_ci(values, level=1 - 2 * alpha)[0]


def noise_p95(null_means: list[float],
              percentile: float = CONVENTION["noise_percentile"]) -> float:
    """95th percentile of the random-entry reference (absence of skill)."""
    if not null_means:
        raise ValueError("a random-entry reference is required")
    ordered = sorted(null_means)
    return ordered[min(len(ordered) - 1, int(percentile * len(ordered)) - 1)]


def max_drawdown(equity: list[float]) -> float:
    peak, worst = (equity[0] if equity else 0.0), 0.0
    for value in equity:
        peak = max(peak, value)
        worst = min(worst, value - peak)
    return worst


def crosses_split(entry_index: int, exit_index: int, split_index: int) -> bool:
    """True when a trade opened in calibration reaches into validation."""
    return entry_index < split_index <= exit_index


def summary(returns: list[float], null_means: list[float],
            alpha: float = bonferroni_alpha(),
            drawdown_limit_r: float | None = None) -> dict:
    if not returns:
        return {"trades": 0, "passes": False}
    mean = statistics.fmean(returns)
    low = lower_bound(returns, alpha)
    p95 = noise_p95(null_means)
    equity, running = [], 0.0
    for value in returns:
        running += value
        equity.append(running)
    drawdown = max_drawdown(equity)
    enough = len(returns) >= CONVENTION["min_trades"]
    above_noise = mean > p95
    drawdown_ok = drawdown_limit_r is None or drawdown >= -abs(drawdown_limit_r)
    if not enough:
        status = "REJECT_POWER"
    elif low > 0 and above_noise and drawdown_ok:
        status = "EDGE"
    else:
        status = "NO_EDGE"
    return {"trades": len(returns), "mean_r": mean, "lower_bound_1malpha": low,
            "noise_p95": p95, "drawdown_r": drawdown, "alpha": alpha,
            "status": status, "passes": status == "EDGE"}


def _selftest() -> int:
    failures = 0

    def check(name, ok, detail=""):
        nonlocal failures
        print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail and not ok else ""))
        failures += 0 if ok else 1

    check("target gives +2R", trade_outcome(100, 99, 102, [(100, 102.5, 99.5, 101)]) == 2.0)
    check("stop gives -1R", trade_outcome(100, 99, 102, [(100, 100.5, 98.5, 99)]) == -1.0)
    check("stop wins when a bar hits both", trade_outcome(100, 99, 102, [(100, 102.5, 98.5, 101)]) == -1.0)
    check("gap beyond stop is worse than -1R", trade_outcome(100, 99, 102, [(98, 98.2, 97.5, 98)]) < -1.0)
    check("short side mirrors", trade_outcome(100, 101, 98, [(100, 100.5, 97.5, 98)], side="short") == 2.0)

    base = trade_outcome(100, 99, 102, [(100, 101.5, 99.5, 101)])
    check("costs reduce R", net_r(base, 1.0, 0, 0) == base)
    for name, kwargs in (("spread", {"spread": 0.2}), ("slippage", {"slippage_side": 0.1}),
                         ("commission", {"commission_r": 0.1}), ("swap", {"swap_r": 0.1})):
        check(f"{name} injection lowers expectancy",
              net_r(base, 1.0, kwargs.get("spread", 0), kwargs.get("slippage_side", 0),
                    kwargs.get("commission_r", 0), kwargs.get("swap_r", 0)) < base)

    check("multiplicity is applied", bonferroni_alpha(0.05, 2) == 0.025)
    check("multiplicity with 3 tests", abs(bonferroni_alpha(0.05, 3) - 0.0166666667) < 1e-9)

    positive = [0.3] * 100
    low, high = block_bootstrap_ci(positive, resamples=2000, seed=1)
    check("bootstrap positive CI", low > 0 and high > 0)
    mixed = [(-1 if i % 2 else 1) for i in range(100)]
    low2, high2 = block_bootstrap_ci(mixed, resamples=2000, seed=1)
    check("bootstrap zero-mean includes 0", low2 <= 0 <= high2)
    check("bootstrap is deterministic with one seed",
          block_bootstrap_ci(positive, resamples=500, seed=5) ==
          block_bootstrap_ci(positive, resamples=500, seed=5))

    check("drawdown known curve", max_drawdown([0, 2, -1, 3, -4, 1]) == -7.0)

    check("a 20-bar trade crosses the split",
          crosses_split(980, 1000, 990) and not crosses_split(900, 920, 990))

    null = [random.Random(7).gauss(0, 0.1) for _ in range(500)]
    strong = summary([0.5] * 120, null)
    check("strong edge passes every criterion", strong["passes"], strong)
    check("mean must beat the random-entry p95",
          not summary([0.0] * 120, null)["passes"])
    check("fewer than 100 trades fails", not summary([0.5] * 50, null)["passes"])
    check("power rejection has its own status",
          summary([0.5] * 50, null)["status"] == "REJECT_POWER")
    check("no edge has its own status", summary([0.0] * 120, null)["status"] == "NO_EDGE")
    check("an edge has its own status", summary([0.5] * 120, null)["status"] == "EDGE")
    # A monotone curve has no drawdown: inject a real loss to exercise the limit.
    tight = summary([1.0, -5.0] + [0.5] * 118, null, drawdown_limit_r=0.1)
    check("drawdown limit is applied", not tight["passes"], tight)

    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())
