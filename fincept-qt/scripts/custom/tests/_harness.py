"""Shared bootstrap for the phase-2 test files.

Run one file at a time, e.g.:

    python scripts/custom/tests/test_overlay.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUBDIRS = (
    "trading_engines/smc",
    "trading_engines/backtesting",
    "trading_engines/journal",
    "trading_engines/risk",
    "trading_engines/strategies",
    "data_providers",
    "data_providers/mt5",
    "data_providers/brvm",
    "data_providers/gdelt",
    "ai_agents",
    "integrations",
    "integrations/ntfy",
)
for _sub in SUBDIRS:
    _p = str(ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)


def mk(closes, symbol="EURUSD", timeframe="M5", spread=0.05):
    """Candles from a close series, deterministic and ISO-timestamped."""
    from smc import Candle

    candles = []
    for i, close in enumerate(closes):
        open_ = closes[i - 1] if i else close
        hour = 9 + (i // 60) % 12
        candles.append(Candle(
            symbol=symbol,
            timeframe=timeframe,
            timestamp=f"2026-01-01T{hour:02d}:{i % 60:02d}:00Z",
            open=open_,
            high=max(open_, close) + spread,
            low=min(open_, close) - spread,
            close=close,
            volume=1.0 + (i % 5),
        ))
    return candles


def tf_series(closes, tf, start="2026-01-01T00:00:00Z", symbol="V75", spread=0.5):
    """Candles on a timeframe's real grid (M1 every minute, H4 every 4 h...)."""
    from datetime import datetime, timedelta

    from smc import Candle

    step = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240}[tf]
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    out = []
    for i, close in enumerate(closes):
        open_ = closes[i - 1] if i else close
        ts = (base + timedelta(minutes=step * i)).isoformat().replace("+00:00", "Z")
        out.append(Candle(symbol=symbol, timeframe=tf, timestamp=ts, open=open_,
                          high=max(open_, close) + spread, low=min(open_, close) - spread,
                          close=close, volume=1.0))
    return out


def run(namespace) -> int:
    failures = 0
    for name, fn in list(namespace.items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as exc:  # noqa: BLE001 - test harness
                failures += 1
                print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    if failures:
        print(f"{failures} test(s) failed")
        return 1
    print("all tests passed")
    return 0
