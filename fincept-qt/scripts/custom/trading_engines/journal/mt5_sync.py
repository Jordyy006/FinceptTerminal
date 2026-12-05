"""MT5 deal/order history -> journal entries.

Pure mapping functions: no MetaTrader5 import here, so they are unit-testable
with plain dicts. `mt5_provider.py --history` supplies the real rows.

A position is reconstructed from its deals (grouped by `position_id`): weighted
entry/exit prices, total P&L (profit + commission + swap + fee), open/close
times. The stop loss comes from the order history when present, which is what
turns a P&L into an R-multiple. Without a stop the trade is still journaled
with `r_multiple = None` - never invented.

Read-only: this module never sends an order.
"""

from __future__ import annotations

from datetime import datetime, timezone

from smc import session_of

_ENTRY_IN = (0, 2)   # DEAL_ENTRY_IN, DEAL_ENTRY_INOUT
_ENTRY_OUT = (1, 3)  # DEAL_ENTRY_OUT, DEAL_ENTRY_OUT_BY


def _get(row, key, default=None):
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _iso(timestamp) -> str:
    if not timestamp:
        return ""
    return datetime.fromtimestamp(int(timestamp), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _weighted_price(rows) -> float | None:
    total_volume = sum(float(_get(r, "volume", 0.0) or 0.0) for r in rows)
    if total_volume <= 0:
        return None
    return sum(float(_get(r, "price", 0.0) or 0.0) * float(_get(r, "volume", 0.0) or 0.0)
               for r in rows) / total_volume


def pair_deals(deals) -> list[dict]:
    """Group deals into closed (and still-open) positions."""
    groups: dict[int, list] = {}
    for deal in deals:
        position_id = int(_get(deal, "position_id", 0) or 0)
        if position_id <= 0:
            continue  # balance / credit operations are not trades
        groups.setdefault(position_id, []).append(deal)

    trades = []
    for position_id, rows in groups.items():
        rows.sort(key=lambda d: int(_get(d, "time", 0) or 0))
        entries = [d for d in rows if int(_get(d, "entry", 0)) in _ENTRY_IN]
        exits = [d for d in rows if int(_get(d, "entry", 0)) in _ENTRY_OUT]
        if not entries:
            continue
        side = "buy" if int(_get(entries[0], "type", 0)) == 0 else "sell"
        pnl = sum(float(_get(d, "profit", 0.0) or 0.0) + float(_get(d, "commission", 0.0) or 0.0)
                  + float(_get(d, "swap", 0.0) or 0.0) + float(_get(d, "fee", 0.0) or 0.0)
                  for d in rows)
        last = exits[-1] if exits else rows[-1]
        trades.append({
            "position_id": position_id,
            "symbol": _get(rows[0], "symbol", "") or "",
            "side": side,
            "volume": sum(float(_get(d, "volume", 0.0) or 0.0) for d in entries),
            "entry_price": _weighted_price(entries),
            "exit_price": _weighted_price(exits) if exits else None,
            "opened_at": min(int(_get(d, "time", 0) or 0) for d in entries),
            "closed_at": max(int(_get(d, "time", 0) or 0) for d in exits) if exits else None,
            "pnl": pnl,
            "profit": sum(float(_get(d, "profit", 0.0) or 0.0) for d in rows),
            "commission": sum(float(_get(d, "commission", 0.0) or 0.0) for d in rows),
            "swap": sum(float(_get(d, "swap", 0.0) or 0.0) for d in rows),
            "fee": sum(float(_get(d, "fee", 0.0) or 0.0) for d in rows),
            "reason": int(_get(last, "reason", 0) or 0),
            "still_open": not exits,
            "entry_ticket": int(_get(entries[0], "order", 0) or 0),
        })
    trades.sort(key=lambda t: t["opened_at"])
    return trades


def stop_for(position_id: int, orders, entry_ticket: int = 0) -> float | None:
    """Latest stop loss recorded for a position (0/None when never set)."""
    candidates = []
    for order in orders:
        oid = int(_get(order, "position_id", 0) or 0)
        if oid != position_id and int(_get(order, "ticket", 0) or 0) != entry_ticket:
            continue
        stop = float(_get(order, "sl", 0.0) or 0.0)
        if stop > 0:
            candidates.append((int(_get(order, "time_setup", 0) or 0), stop))
    if not candidates:
        return None
    return sorted(candidates)[-1][1]


def to_journal(trades, orders=(), specs: dict | None = None) -> list[dict]:
    """Journal entries for `pair_deals` output.

    `specs` maps symbol -> {"contract_size", "point", "digits"} (see
    `spec_from_symbol_info`). Risk in money = |entry - stop| * volume *
    contract_size; a trade without a stop keeps `r_multiple = None`.
    """
    specs = specs or {}
    entries = []
    for trade in trades:
        stop = stop_for(trade["position_id"], orders, trade.get("entry_ticket", 0))
        spec = specs.get(trade["symbol"], {})
        contract = float(spec.get("contract_size", 0.0) or 0.0)
        risk_money = None
        r_multiple = None
        if stop and trade.get("entry_price") and contract > 0:
            risk_money = abs(trade["entry_price"] - stop) * float(trade["volume"]) * contract
            if risk_money > 0:
                r_multiple = trade["pnl"] / risk_money
        when = trade.get("closed_at") or trade.get("opened_at")
        entries.append({
            "symbol": trade["symbol"],
            "timeframe": "",
            "timestamp": _iso(when),
            "session": session_of(_iso(when)) if when else "other",
            "setup": "mt5",
            "bias": trade["side"],
            "entry": trade.get("entry_price"),
            "stop": stop,
            "target": None,
            "risk": risk_money,
            "r_multiple": r_multiple,
            "executed": True,
            "exit_reason": f"mt5:{trade.get('reason', 0)}",
            "followed_plan": True,
            "notes": f"MT5 position {trade['position_id']}" + (" (open)" if trade.get("still_open") else ""),
            "tags": ["mt5"],
            "pnl": trade["pnl"],
            "external_id": f"mt5:{trade['position_id']}",
            "position_id": trade["position_id"],
            "closed_at": _iso(trade.get("closed_at")),
        })
    return entries


def spec_from_symbol_info(info) -> dict:
    """Instrument specifics from an MT5 SymbolInfo-like row."""
    return {
        "contract_size": float(_get(info, "trade_contract_size", 0.0) or 0.0),
        "point": float(_get(info, "point", 0.0) or 0.0),
        "digits": int(_get(info, "digits", 0) or 0),
        "tick_size": float(_get(info, "trade_tick_size", 0.0) or 0.0),
        "tick_value": float(_get(info, "trade_tick_value", 0.0) or 0.0),
    }
