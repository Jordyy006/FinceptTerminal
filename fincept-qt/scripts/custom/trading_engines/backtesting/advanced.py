"""Walk-forward, Monte Carlo and strategy optimizer (pure Python)."""

from __future__ import annotations

import random
from typing import Sequence


def walk_forward(equity_curve: Sequence[float], window: int) -> list[dict]:
    """Split equity curve into rolling in-sample / out-of-sample windows."""
    folds = []
    for i in range(window, len(equity_curve)):
        is_slice = equity_curve[i - window : i]
        oos = equity_curve[i : i + 1]
        folds.append({"in_sample": is_slice, "out_of_sample": oos})
    return folds


def monte_carlo(trade_returns: Sequence[float], n_sims: int = 1000, seed: int = 42) -> dict:
    """Bootstrap equity paths from trade returns."""
    rng = random.Random(seed)
    if not trade_returns:
        return {"error": "no trades"}
    finals = []
    max_dds = []
    for _ in range(n_sims):
        eq = 1.0
        peak = 1.0
        mdd = 0.0
        for _ in range(len(trade_returns)):
            eq *= 1 + rng.choice(trade_returns)
            peak = max(peak, eq)
            mdd = max(mdd, (peak - eq) / peak)
        finals.append(eq)
        max_dds.append(mdd)
    finals.sort()
    return {
        "median_final": finals[len(finals) // 2],
        "p5": finals[int(len(finals) * 0.05)],
        "p95": finals[int(len(finals) * 0.95)],
        "median_max_dd": sorted(max_dds)[len(max_dds) // 2],
    }


def grid_search(param_grid: dict[str, list], objective) -> dict:
    """Brute-force optimizer. `objective(params) -> float` (higher is better)."""
    keys = list(param_grid)
    best = {"score": float("-inf"), "params": {}}
    def rec(i, cur):
        if i == len(keys):
            s = objective(cur)
            if s > best["score"]:
                best["score"], best["params"] = s, dict(cur)
            return
        for v in param_grid[keys[i]]:
            cur[keys[i]] = v
            rec(i + 1, cur)
    rec(0, {})
    return best