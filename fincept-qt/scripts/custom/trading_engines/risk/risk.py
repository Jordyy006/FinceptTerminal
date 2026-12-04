"""Position sizing and risk limits.

Pure functions. `size_position` is the only place volume is derived from risk;
execution layers must call it rather than computing lots themselves.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RiskLimits:
    max_risk_pct: float = 1.0          # % of equity per trade
    max_daily_loss_pct: float = 3.0
    max_drawdown_pct: float = 10.0
    max_consecutive_losses: int = 4
    min_rr: float = 1.5
    max_open_positions: int = 5


def size_position(equity: float, entry: float, stop: float, limits: RiskLimits,
                  tick_size: float = 0.0, tick_value: float = 0.0) -> dict:
    """Volume from allowed risk. Returns 0 when the trade breaks a limit."""
    if equity <= 0 or entry == stop:
        return {"volume": 0.0, "reason": "invalid equity or stop"}
    risk_per_unit = abs(entry - stop)
    if tick_size > 0 and tick_value > 0:
        risk_per_unit = risk_per_unit / tick_size * tick_value
    if risk_per_unit <= 0:
        return {"volume": 0.0, "reason": "invalid risk per unit"}
    risk_budget = equity * limits.max_risk_pct / 100.0
    volume = risk_budget / risk_per_unit
    return {"volume": volume, "risk_budget": risk_budget, "risk_per_unit": risk_per_unit}


def check_limits(state: dict, limits: RiskLimits, new_risk: float = 0.0) -> dict:
    """state: {equity, peak_equity, daily_pnl, consecutive_losses, open_positions}."""
    equity = state.get("equity", 0.0)
    peak = state.get("peak_equity", equity)
    dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
    daily_loss_pct = -state.get("daily_pnl", 0.0) / equity * 100.0 if equity > 0 else 0.0

    if dd >= limits.max_drawdown_pct:
        return {"ok": False, "reason": f"drawdown {dd:.1f}% >= {limits.max_drawdown_pct}%"}
    if daily_loss_pct >= limits.max_daily_loss_pct:
        return {"ok": False, "reason": f"daily loss {daily_loss_pct:.1f}% >= {limits.max_daily_loss_pct}%"}
    if state.get("consecutive_losses", 0) >= limits.max_consecutive_losses:
        return {"ok": False, "reason": "consecutive loss limit"}
    if state.get("open_positions", 0) >= limits.max_open_positions:
        return {"ok": False, "reason": "max open positions"}
    if new_risk > equity * limits.max_risk_pct / 100.0:
        return {"ok": False, "reason": "new risk exceeds per-trade budget"}
    return {"ok": True, "drawdown_pct": dd, "daily_loss_pct": daily_loss_pct}