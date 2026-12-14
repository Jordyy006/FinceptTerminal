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
    there is no silent raw price-distance fallback. Limits are validated
    here under the validate_limits contract; non-finite intermediate or
    final results raise instead of returning an infinite volume.
    """
    validate_limits(limits)
    typed = (equity, entry, stop, tick_size, tick_value)
    if any(isinstance(v, bool) or isinstance(v, str)
           or not isinstance(v, (int, float)) for v in typed):
        _log.error("size_position refused: untyped input "
                   "(equity=%r entry=%r stop=%r tick_size=%r tick_value=%r)",
                   equity, entry, stop, tick_size, tick_value)
        raise ValueError("untyped input to size_position: bool/str/non-numeric refused")
    try:
        equity, entry, stop, tick_size, tick_value = (
            float(equity), float(entry), float(stop), float(tick_size), float(tick_value))
    except OverflowError:
        _log.error("size_position refused: numeric overflow")
        raise ValueError("numeric overflow in size_position input")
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
    if not all(math.isfinite(v) for v in (risk_per_unit, risk_budget, volume)):
        _log.error("size_position refused: non-finite sizing result "
                   "(risk_per_unit=%r risk_budget=%r volume=%r)",
                   risk_per_unit, risk_budget, volume)
        raise ValueError("non-finite sizing result")
    return {"volume": volume, "risk_budget": risk_budget, "risk_per_unit": risk_per_unit}


def check_limits(state: dict, limits: RiskLimits, new_risk: float = 0.0) -> dict:
    """state: {equity, peak_equity, daily_pnl, consecutive_losses, open_positions}.

    Fail-closed: untyped values (bool/str/non-numeric are not accepted as
    financial data), non-finite numbers, negative or non-integer counters,
    negative new_risk, or an incoherent account state refuse the trade.
    All fields are type-checked before any comparison.
    """
    try:
        validate_limits(limits)
    except (ValueError, TypeError, AttributeError) as exc:
        _log.error("check_limits refused: %s", exc)
        return {"ok": False, "reason": "invalid risk limits"}
    if not isinstance(state, dict):
        _log.error("check_limits refused: account state is not a dict: %r", state)
        return {"ok": False, "reason": "invalid account state"}
    raw_equity = state.get("equity", 0.0)
    raw_peak = state.get("peak_equity", raw_equity)
    raw_daily = state.get("daily_pnl", 0.0)
    raw_consec = state.get("consecutive_losses", 0)
    raw_open = state.get("open_positions", 0)
    typed = (raw_equity, raw_peak, raw_daily, raw_consec, raw_open, new_risk)
    if any(isinstance(v, bool) or isinstance(v, str)
           or not isinstance(v, (int, float)) for v in typed):
        _log.error("check_limits refused: untyped account state %r new_risk=%r",
                   state, new_risk)
        return {"ok": False, "reason": "untyped account state"}
    try:
        equity = float(raw_equity)
        peak = float(raw_peak)
        daily_pnl = float(raw_daily)
        consec = float(raw_consec)
        open_pos = float(raw_open)
        new_risk_f = float(new_risk)
    except OverflowError:
        _log.error("check_limits refused: numeric overflow in account state")
        return {"ok": False, "reason": "numeric overflow in account state"}
    if not all(math.isfinite(v) for v in
               (equity, peak, daily_pnl, consec, open_pos, new_risk_f)):
        _log.error("check_limits refused: non-finite account state "
                   "(equity=%r peak=%r daily_pnl=%r new_risk=%r)",
                   equity, peak, daily_pnl, new_risk_f)
        return {"ok": False, "reason": "non-finite account state"}
    if consec < 0 or open_pos < 0 or not consec.is_integer() \
            or not open_pos.is_integer():
        _log.error("check_limits refused: invalid counters "
                   "(consecutive_losses=%r open_positions=%r)", raw_consec, raw_open)
        return {"ok": False, "reason": "invalid counters in account state"}
    if new_risk_f < 0:
        _log.error("check_limits refused: negative new_risk=%r", new_risk_f)
        return {"ok": False, "reason": "negative new risk"}
    if equity <= 0 or peak < 0 or peak < equity:
        _log.error("check_limits refused: incoherent account state "
                   "(equity=%r peak_equity=%r)", equity, peak)
        return {"ok": False, "reason": "incoherent account state"}
    dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
    daily_loss_pct = -daily_pnl / equity * 100.0 if equity > 0 else 0.0

    if dd >= limits.max_drawdown_pct:
        return {"ok": False, "reason": f"drawdown {dd:.1f}% >= {limits.max_drawdown_pct}%"}
    if daily_loss_pct >= limits.max_daily_loss_pct:
        return {"ok": False, "reason": f"daily loss {daily_loss_pct:.1f}% >= {limits.max_daily_loss_pct}%"}
    if consec >= limits.max_consecutive_losses:
        return {"ok": False, "reason": "consecutive loss limit"}
    if open_pos >= limits.max_open_positions:
        return {"ok": False, "reason": "max open positions"}
    risk_budget = equity * limits.max_risk_pct / 100.0
    if not math.isfinite(risk_budget):
        _log.error("check_limits refused: non-finite risk budget")
        return {"ok": False, "reason": "non-finite risk budget"}
    if new_risk_f > risk_budget:
        return {"ok": False, "reason": "new risk exceeds per-trade budget"}
    return {"ok": True, "drawdown_pct": dd, "daily_loss_pct": daily_loss_pct}


def validate_limits(limits: RiskLimits) -> None:
    """Refuse incomplete/invalid risk parameters at startup (fail fast).

    Typed first: bool/str/non-numeric and non-integer counters are refused
    before any comparison runs.
    """
    if not isinstance(limits, RiskLimits):
        _log.error("invalid risk limits: not a RiskLimits instance: %r", limits)
        raise ValueError("limits must be a RiskLimits instance")
    problems = []

    def _is_number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def _is_int(value):
        return isinstance(value, int) and not isinstance(value, bool)

    for field_name in ("max_risk_pct", "max_daily_loss_pct", "max_drawdown_pct", "min_rr"):
        value = getattr(limits, field_name)
        if not _is_number(value):
            problems.append(f"{field_name} must be a number")
        else:
            try:
                finite = math.isfinite(value)
            except OverflowError:
                finite = False
            if not finite:
                problems.append(f"{field_name} must be finite")
    for field_name in ("max_consecutive_losses", "max_open_positions"):
        if not _is_int(getattr(limits, field_name)):
            problems.append(f"{field_name} must be an integer")
    if _is_number(limits.max_risk_pct) and not limits.max_risk_pct > 0:
        problems.append("max_risk_pct must be > 0")
    if _is_number(limits.max_daily_loss_pct) and not limits.max_daily_loss_pct > 0:
        problems.append("max_daily_loss_pct must be > 0")
    if _is_number(limits.max_drawdown_pct) and not limits.max_drawdown_pct > 0:
        problems.append("max_drawdown_pct must be > 0")
    if _is_int(limits.max_consecutive_losses) and not limits.max_consecutive_losses >= 1:
        problems.append("max_consecutive_losses must be >= 1")
    if _is_number(limits.min_rr) and not limits.min_rr >= 0:
        problems.append("min_rr must be >= 0")
    if _is_int(limits.max_open_positions) and not limits.max_open_positions >= 1:
        problems.append("max_open_positions must be >= 1")
    if problems:
        _log.error("invalid risk limits: %s", "; ".join(problems))
        raise ValueError("incomplete/invalid risk limits: " + "; ".join(problems))