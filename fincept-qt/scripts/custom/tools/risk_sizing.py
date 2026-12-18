#!/usr/bin/env python3
"""Position sizing on ALLOCATED capital (FQI-002-10 Lot D, non-executing).

Pure functions only: no MT5 call, no order API (not even order_calc_*).
The system reasons on `capital_allocated`, a parameter distinct from
account equity: effective capital = min(allocated, equity). All limits
(per-trade risk, daily loss) are computed on that allocated capital and
on a system-specific PnL register (magic number), never on the whole
account. Fail-closed: any invalid input, or a broker minimum volume
above the risk budget, is a refusal - the limit is never exceeded by
rounding up.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class SizingResult:
    ok: bool
    lots: float
    effective_capital: float
    risk_amount: float
    reason: str = ""


def _finite_positive(*values) -> bool:
    return all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0
               for v in values)


def effective_capital(capital_allocated: float, equity: float) -> float:
    if not _finite_positive(capital_allocated, equity):
        raise ValueError("capital_allocated and equity must be finite and > 0")
    return min(float(capital_allocated), float(equity))


def size_position(*, capital_allocated, equity, risk_pct, entry_price,
                  stop_price, tick_size, tick_value, vol_min, vol_step,
                  vol_max) -> SizingResult:
    """Largest step-aligned volume whose stop risk fits the budget.

    Refuses (ok=False, lots=0, reason set) on any invalid input or when
    even the broker minimum volume would exceed the risk budget.
    """
    def refuse(reason, eff=0.0, risk_amount=0.0):
        return SizingResult(False, 0.0, eff, risk_amount, reason)

    if not _finite_positive(capital_allocated, equity, entry_price,
                            stop_price, tick_size, tick_value,
                            vol_min, vol_step, vol_max):
        return refuse("non-positive or non-finite input")
    if not (0 < risk_pct <= 5.0):
        return refuse("risk_pct out of sane range (0, 5]")
    eff = effective_capital(capital_allocated, equity)
    risk_amount = eff * risk_pct / 100.0
    risk_distance = abs(float(entry_price) - float(stop_price))
    if risk_distance <= 0:
        return refuse("zero stop distance", eff, risk_amount)
    per_lot = risk_distance / tick_size * tick_value
    if per_lot <= 0:
        return refuse("non-positive per-lot risk", eff, risk_amount)
    raw = risk_amount / per_lot
    steps = math.floor(raw / vol_step + 1e-9)
    lots = steps * vol_step
    if lots < vol_min - 1e-12:
        return refuse(
            f"minimum volume {vol_min} exceeds risk budget "
            f"(raw {raw:.4f} lots for ${risk_amount:.2f} risk)",
            eff, risk_amount)
    if lots > vol_max:
        lots = vol_max
    lots = round(lots, 8)
    return SizingResult(True, lots, eff, risk_amount, "")


def min_risk_at_min_volume(*, stop_distance, tick_size, tick_value,
                           vol_min) -> float:
    """Dollar risk of one minimum-volume position at a given stop distance."""
    if not _finite_positive(stop_distance, tick_size, tick_value, vol_min):
        raise ValueError("inputs must be finite and > 0")
    return stop_distance / tick_size * tick_value * vol_min


def min_capital_for(stop_distance, tick_size, tick_value, vol_min,
                    risk_pct) -> float:
    """Allocated capital needed so vol_min fits inside risk_pct."""
    if not _finite_positive(risk_pct) or risk_pct > 100:
        raise ValueError("risk_pct must be in (0, 100]")
    return min_risk_at_min_volume(stop_distance=stop_distance,
                                  tick_size=tick_size,
                                  tick_value=tick_value,
                                  vol_min=vol_min) * 100.0 / risk_pct


def daily_loss_ok(pnl_today_system, capital_allocated, equity,
                  daily_limit_pct=2.0) -> bool:
    """True while the system's realized daily PnL stays above -limit."""
    eff = effective_capital(capital_allocated, equity)
    return pnl_today_system > -eff * daily_limit_pct / 100.0
