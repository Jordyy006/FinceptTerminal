"""Journal performance analytics.

R-based metrics over executed journal entries, plus breakdowns by instrument,
session, timeframe and setup. Accepts JournalEntry objects or plain dicts (the
JSON form used by the CLI), so the same code serves the UI, the bot and tests.

Definitions
    expectancy_r   mean R per executed trade (= win% * avg win R - loss% * avg loss R)
    profit_factor  gross positive R / |gross negative R|; None when there is no
                   loss, with `profit_factor_infinite` set instead of inf
                   (inf is not valid JSON)
    max_drawdown_r largest fall from a running peak of the cumulative R curve
    win_rate       fraction of executed trades with R > 0
"""

from __future__ import annotations

from typing import Iterable


def _value(row, key, default=None):
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _r(row) -> float | None:
    value = _value(row, "r_multiple")
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _executed(row) -> bool:
    return bool(_value(row, "executed", False))


def profit_factor(rs: Iterable[float]) -> tuple[float | None, bool]:
    """(value, infinite). None + infinite=False when there is no result."""
    gross_profit = 0.0
    gross_loss = 0.0
    for r in rs:
        if r > 0:
            gross_profit += r
        elif r < 0:
            gross_loss += -r
    if gross_loss == 0:
        return (None, gross_profit > 0)
    return (gross_profit / gross_loss, False)


def max_drawdown(curve: Iterable[float]) -> dict:
    peak = float("-inf")
    peak_value = 0.0
    worst = 0.0
    worst_peak = 0.0
    worst_value = 0.0
    for value in curve:
        if value > peak:
            peak = value
            peak_value = value
        fall = peak - value
        if fall > worst:
            worst = fall
            worst_peak = peak_value
            worst_value = value
    return {"max_drawdown_r": worst, "peak_r": worst_peak, "trough_r": worst_value}


def _group(rs: list[float]) -> dict:
    if not rs:
        return {"trades": 0}
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r < 0]
    pf, pf_inf = profit_factor(rs)
    total = sum(rs)
    return {
        "trades": len(rs),
        "win_rate": len(wins) / len(rs),
        "total_r": total,
        "avg_r": total / len(rs),
        "expectancy_r": total / len(rs),
        "profit_factor": pf,
        "profit_factor_infinite": pf_inf,
        "avg_win_r": sum(wins) / len(wins) if wins else 0.0,
        "avg_loss_r": sum(losses) / len(losses) if losses else 0.0,
    }


def _by(rows: list, key: str) -> dict[str, dict]:
    buckets: dict[str, list[float]] = {}
    for row in rows:
        label = _value(row, key, None)
        if label in (None, ""):
            continue
        buckets.setdefault(str(label), []).append(_r(row) or 0.0)
    return {label: _group(rs) for label, rs in sorted(buckets.items())}


def performance(entries: Iterable, start_equity: float | None = None, risk_pct: float = 1.0) -> dict:
    rows = [e for e in entries if _executed(e) and _r(e) is not None]
    if not rows:
        return {"trades": 0}

    rs = [_r(e) or 0.0 for e in rows]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r < 0]
    breakeven = [r for r in rs if r == 0]
    total = sum(rs)
    pf, pf_inf = profit_factor(rs)

    cumulative: list[float] = []
    running = 0.0
    for r in rs:
        running += r
        cumulative.append(running)
    dd = max_drawdown([0.0] + cumulative)

    # streaks
    best_win = best_loss = 0
    cur_win = cur_loss = 0
    for r in rs:
        if r > 0:
            cur_win += 1
            cur_loss = 0
        elif r < 0:
            cur_loss += 1
            cur_win = 0
        else:
            cur_win = cur_loss = 0
        best_win = max(best_win, cur_win)
        best_loss = max(best_loss, cur_loss)

    result = {
        "trades": len(rows),
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": len(breakeven),
        "win_rate": len(wins) / len(rows),
        "total_r": total,
        "avg_r": total / len(rows),
        "expectancy_r": total / len(rows),
        "profit_factor": pf,
        "profit_factor_infinite": pf_inf,
        "avg_win_r": sum(wins) / len(wins) if wins else 0.0,
        "avg_loss_r": sum(losses) / len(losses) if losses else 0.0,
        "payoff_ratio": (sum(wins) / len(wins)) / abs(sum(losses) / len(losses))
        if wins and losses else None,
        "largest_win_r": max(wins) if wins else 0.0,
        "largest_loss_r": min(losses) if losses else 0.0,
        "max_win_streak": best_win,
        "max_loss_streak": best_loss,
        "max_drawdown_r": dd["max_drawdown_r"],
        "cumulative_r_curve": cumulative,
        "by_instrument": _by(rows, "symbol"),
        "by_session": _by(rows, "session"),
        "by_timeframe": _by(rows, "timeframe"),
        "by_setup": _by(rows, "setup"),
    }

    if start_equity is not None and start_equity > 0:
        risk_amount = float(start_equity) * float(risk_pct) / 100.0
        equity_curve = [float(start_equity) + c * risk_amount for c in cumulative]
        eq_dd = max_drawdown([float(start_equity)] + equity_curve)
        result["start_equity"] = float(start_equity)
        result["risk_pct"] = float(risk_pct)
        result["equity_curve"] = equity_curve
        result["max_drawdown_pct"] = (
            eq_dd["max_drawdown_r"] / eq_dd["peak_r"] * 100.0 if eq_dd["peak_r"] > 0 else 0.0
        )
    return result
