#!/usr/bin/env python3
"""System-only PnL register on ALLOCATED capital (FQI-002-11 Lot D §4).

Pure computations over deal records (objects or dicts with magic, entry,
profit, commission, swap, time). Only this system's deals (magic match)
count. OUT deals (entry==1) are realized; IN deals are ignored for PnL.
No MT5 call here - fetching lives in demo_executor/order_manager.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

MAGIC = 20261217


def _get(deal, name, default=0):
    if isinstance(deal, dict):
        return deal.get(name, default)
    return getattr(deal, name, default)


def system_deals(deals, magic=MAGIC):
    return [d for d in (deals or ()) if int(_get(d, "magic", -1)) == magic]


def realized_pnl(deals, magic=MAGIC) -> float:
    total = 0.0
    for d in system_deals(deals, magic):
        if int(_get(d, "entry", -1)) != 1:  # OUT only
            continue
        total += float(_get(d, "profit", 0.0)) + float(_get(d, "commission", 0.0)) \
            + float(_get(d, "swap", 0.0))
    return total


def pnl_curve(deals, magic=MAGIC):
    """Cumulative realized PnL over OUT deals in time order."""
    outs = [d for d in system_deals(deals, magic) if int(_get(d, "entry", -1)) == 1]
    outs.sort(key=lambda d: _get(d, "time", 0))
    curve, total = [], 0.0
    for d in outs:
        total += float(_get(d, "profit", 0.0)) + float(_get(d, "commission", 0.0)) \
            + float(_get(d, "swap", 0.0))
        curve.append((_get(d, "time", 0), round(total, 2)))
    return curve


def max_drawdown(deals, magic=MAGIC) -> float:
    peak, worst, total = 0.0, 0.0, 0.0
    outs = [d for d in system_deals(deals, magic) if int(_get(d, "entry", -1)) == 1]
    outs.sort(key=lambda d: _get(d, "time", 0))
    for d in outs:
        total += float(_get(d, "profit", 0.0)) + float(_get(d, "commission", 0.0)) \
            + float(_get(d, "swap", 0.0))
        peak = max(peak, total)
        worst = min(worst, total - peak)
    return worst


def stop_state(*, pnl_today, pnl_cumulative, capital_allocated, equity,
               daily_limit_pct=2.0, cumulative_limit_pct=10.0):
    """(allowed, reason) on ALLOCATED capital: effective = min(alloc, equity).

    Breach of either limit stops sends until a written decider reset.
    """
    eff = min(float(capital_allocated), float(equity))
    if eff <= 0:
        return False, "non-positive effective capital"
    if pnl_today <= -eff * daily_limit_pct / 100.0:
        return False, f"daily loss limit breached ({pnl_today:.2f} <= " \
                      f"-{eff * daily_limit_pct / 100.0:.2f} on allocated {eff:.2f})"
    if pnl_cumulative <= -eff * cumulative_limit_pct / 100.0:
        return False, f"cumulative loss limit breached ({pnl_cumulative:.2f} <= " \
                      f"-{eff * cumulative_limit_pct / 100.0:.2f} on allocated {eff:.2f})"
    return True, ""


def fetch_system_deals(mt5, days_back=30, magic=MAGIC):
    """Read-only: this system's deals over the last `days_back` days."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days_back)
    try:
        deals = mt5.history_deals_get(start, end)
    except Exception:
        return None
    if deals is None:
        return None
    return system_deals(deals, magic)
