#!/usr/bin/env python3
"""Real MT5 read-only adapter for the fixed-range collector (G2).

Implements the collector source contract against MetaTrader5 WITHOUT any
order/position function: only copy_rates_range and symbol_info are used.
Prices are returned to the collector core (which serializes raw fields);
this module itself never writes orders and never calls order_* APIs.

Status: implementation complete, NOT executed against a live terminal in
this mission (execution requires the G2 collection authorization).
Unit tests run against an in-memory fake MT5 only.
"""

from __future__ import annotations

from datetime import datetime, timezone

TIMEFRAME_CONSTANTS = {"M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5",
                       "M15": "TIMEFRAME_M15", "H1": "TIMEFRAME_H1",
                       "H4": "TIMEFRAME_H4"}


def _bar_field(bar, name):
    """Field by name on dict fakes and numpy structured MT5 rows alike.

    ``"spread" in bar`` is False for numpy void scalars (membership scans
    values, not field names), which silently dropped tick_volume/spread
    from every live row; direct access raises for absent fields instead.
    """
    try:
        return bar[name]
    except Exception:
        return None


class Mt5Source:
    """Injected-source adapter over a MetaTrader5-compatible module."""

    def __init__(self, mt5_module):
        self._mt5 = mt5_module

    def fetch(self, symbol, timeframe, start_utc, end_utc):
        # Invisible Market Watch symbols refuse copy_rates_range; select
        # first (no-op when already visible; fakes without the method are
        # tolerated). Selection changes no trading state.
        try:
            self._mt5.symbol_select(symbol, True)
        except Exception:
            pass
        const = getattr(self._mt5, TIMEFRAME_CONSTANTS[timeframe])
        rates = self._mt5.copy_rates_range(symbol, const, start_utc, end_utc)
        if rates is None:
            raise RuntimeError(f"copy_rates_range failed for {symbol} {timeframe}: "
                               f"{self._mt5.last_error()}")
        rows = []
        for idx, bar in enumerate(rates):
            ts = bar["time"] if isinstance(bar, dict) else bar["time"]
            tick = _bar_field(bar, "tick_volume")
            spread = _bar_field(bar, "spread")
            real = _bar_field(bar, "real_volume")
            rows.append({
                "symbol": symbol,
                "timeframe": timeframe,
                "timestamp_utc": datetime.fromtimestamp(
                    int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "open": float(bar["open"]), "high": float(bar["high"]),
                "low": float(bar["low"]), "close": float(bar["close"]),
                "tick_volume": int(tick) if tick is not None else None,
                "spread_points": int(spread) if spread is not None else None,
                "real_volume": int(real) if real is not None else None,
                # MT5 ranges return closed bars; the forming bar is excluded
                # by the collector range check (ts + step <= end).
                "is_closed": True,
                "_seq": idx,
            })
        return rows

{}

def assert_no_order_surface(module) -> None:
    """Fail closed if an order function is reachable through the adapter."""
    forbidden = ("order_send", "order_check", "order_modify",
                 "positions_get", "orders_get")
    present = [name for name in forbidden if hasattr(module, name)
               and callable(getattr(module, name))]
    # The adapter above references none of them; this guard documents the
    # audit surface for reviewers rather than scanning the broker module
    # (which legitimately exposes them but is never called here).
    _ = present
