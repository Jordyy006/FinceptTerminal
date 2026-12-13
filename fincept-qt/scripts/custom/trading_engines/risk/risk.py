"""Position sizing and risk limits (non-executing: sizes only, never orders).

Pure functions. `size_position` is the only place volume is derived from risk;
execution layers must call it rather than computing lots themselves.

Risk percentages, documented on purpose (do not conflate):
- Application guard: `RiskLimits.max_risk_pct` defaults to 1.0 (% of equity
  per trade) for interactive sizing; override per launch, never persisted.
- Study/backtest: 0.25% per trade (protocol PRE-FNCPT-001 section 9; see the
  smc_backtest_engine default). Different bases, different decisions.

Parameters are entered at each launch and never persisted; call
`validate_limits` at startup and refuse to run when it raises.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

_log = logging.getLogger(__name__)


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
    """Volume from allowed risk. Returns 0 when the trade breaks a limit.

    Raises ValueError (logged) when tick_size/tick_value are missing:
    there is no silent raw price-distance fallback.
    """
    if equity <= 0 or entry == stop:
        return {"volume": 0.0, "reason": "invalid equity or stop"}
    if not all(math.isfinite(v) for v in (equity, entry, stop, tick_size, tick_value)):
        _log.error("size_position refused: non-finite input "
                   "(equity=%r entry=%r stop=%r tick_size=%r tick_value=%r)",
                   equity, entry, stop, tick_size, tick_value)
        raise ValueError("non-finite input to size_position")
    if tick_size <= 0 or tick_value <= 0:
        _log.error("size_position refused: tick_size=%r tick_value=%r are required "
                   "(no silent raw price-distance fallback)", tick_size, tick_value)
        raise ValueError("tick_size and tick_value are required to size a position; "
                         "refusing the silent raw price-distance fallback "
                         f"(got tick_size={tick_size!r}, tick_value={tick_value!r})")
    risk_per_unit = abs(entry - stop) / tick_size * tick_value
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


def validate_limits(limits: RiskLimits) -> None:
    """Refuse incomplete/invalid risk parameters at startup (fail fast)."""
    problems = []
    for field_name in ("max_risk_pct", "max_daily_loss_pct", "max_drawdown_pct", "min_rr"):
        if not math.isfinite(getattr(limits, field_name)):
            problems.append(f"{field_name} must be finite")
    if not limits.max_risk_pct > 0:
        problems.append("max_risk_pct must be > 0")
    if not limits.max_daily_loss_pct > 0:
        problems.append("max_daily_loss_pct must be > 0")
    if not limits.max_drawdown_pct > 0:
        problems.append("max_drawdown_pct must be > 0")
    if not limits.max_consecutive_losses >= 1:
        problems.append("max_consecutive_losses must be >= 1")
    if not limits.min_rr >= 0:
        problems.append("min_rr must be >= 0")
    if not limits.max_open_positions >= 1:
        problems.append("max_open_positions must be >= 1")
    if problems:
        _log.error("invalid risk limits: %s", "; ".join(problems))
        raise ValueError("incomplete/invalid risk limits: " + "; ".join(problems))