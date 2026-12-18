#!/usr/bin/env python3
"""Allocated-capital feasibility table from LIVE symbol properties.

Read-only: symbol_info + recent M15 rates for a typical stop distance
(1 x ATR14 M15). For each symbol: minimum dollar risk at broker
minimum volume, and the allocated capital required for that minimum
to fit within 0.25% / 0.5% / 1% risk budgets. Prints one JSON object.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
TOOLS = HERE.parent
for p in (str(TOOLS), str(TOOLS.parent / "trading_engines" / "smc")):
    if p not in sys.path:
        sys.path.insert(0, p)

import risk_sizing  # noqa: E402

DEFAULT_SYMBOLS = [
    "Volatility 75 (1s) Index", "Drift Switch Index 10",
    "Drift Switch Index 20", "Drift Switch Index 30",
    "Jump 10 Index", "EURUSD", "GBPUSD", "XAUUSD",
]


def atr14(mt5, symbol):
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 0, 60)
    if rates is None or len(rates) < 15:
        return None
    trs = []
    prev_close = None
    for r in rates:
        h, l, c = float(r["high"]), float(r["low"]), float(r["close"])
        trs.append(h - l if prev_close is None
                   else max(h - l, abs(h - prev_close), abs(l - prev_close)))
        prev_close = c
    return sum(trs[-14:]) / 14.0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    a = ap.parse_args(argv)
    import MetaTrader5 as mt5
    if not mt5.initialize():
        print(json.dumps({"status": "REFUSED",
                          "reason": f"initialize failed: {mt5.last_error()}"}))
        return 2
    try:
        rows = []
        for symbol in [s.strip() for s in a.symbols.split(",") if s.strip()]:
            info = mt5.symbol_info(symbol)
            if info is None:
                rows.append({"symbol": symbol, "error": "unknown symbol"})
                continue
            stop = atr14(mt5, symbol)
            row = {
                "symbol": symbol, "point": float(info.point),
                "trade_tick_size": float(info.trade_tick_size),
                "trade_tick_value": float(info.trade_tick_value),
                "volume_min": float(info.volume_min),
                "volume_step": float(info.volume_step),
                "volume_max": float(info.volume_max),
                "atr14_m15_typical_stop": None if stop is None else round(stop, 5),
            }
            if stop:
                row["min_risk_usd_at_vol_min"] = round(
                    risk_sizing.min_risk_at_min_volume(
                        stop_distance=stop,
                        tick_size=float(info.trade_tick_size),
                        tick_value=float(info.trade_tick_value),
                        vol_min=float(info.volume_min)), 4)
                for pct in (0.25, 0.5, 1.0):
                    row[f"min_capital_for_{pct}pct_usd"] = round(
                        risk_sizing.min_capital_for(
                            stop, float(info.trade_tick_size),
                            float(info.trade_tick_value),
                            float(info.volume_min), pct), 2)
            rows.append(row)
        print(json.dumps({
            "status": "OK",
            "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rows": rows,
        }, indent=1))
        return 0
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
