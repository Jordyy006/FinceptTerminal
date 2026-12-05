"""Read-only MetaTrader 5 data provider.

Level 1 (this file): candles, ticks, symbol info, account info.
Level 2 (positions/orders): read-only.
Level 3 (order send): NOT implemented here — disabled by default.

Output is one JSON object on stdout. Three modes:

    python mt5_provider.py --symbol EURUSD --timeframe M1 --count 200
    python mt5_provider.py --symbol EURUSD --timeframe M1 --analyze
    python mt5_provider.py --symbol EURUSD --mtf H1,M15,M5

`--analyze` adds the deterministic SMC snapshot for that timeframe.
`--mtf` fetches several timeframes in one MT5 session and adds the
multi-timeframe confluence report.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, is_dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

# The SMC engine lives next to this provider under scripts/custom/. Adding its
# directory keeps `from smc import ...` / `from mtf import ...` working when the
# script is launched by PythonRunner with scripts/ as the working directory.
_CUSTOM_ROOT = Path(__file__).resolve().parents[2]
_SMC_DIR = _CUSTOM_ROOT / "trading_engines" / "smc"
if str(_SMC_DIR) not in sys.path:
    sys.path.insert(0, str(_SMC_DIR))

from smc import Candle, analyze  # noqa: E402
from mtf import analyze_mtf  # noqa: E402

_JOURNAL_DIR = _CUSTOM_ROOT / "trading_engines" / "journal"
if str(_JOURNAL_DIR) not in sys.path:
    sys.path.insert(0, str(_JOURNAL_DIR))

from mt5_sync import pair_deals, spec_from_symbol_info, to_journal  # noqa: E402

TIMEFRAMES = {
    "M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15",
    "M30": "TIMEFRAME_M30", "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4",
    "D1": "TIMEFRAME_D1", "W1": "TIMEFRAME_W1", "MN1": "TIMEFRAME_MN1",
}


def _mt5():
    try:
        import MetaTrader5 as mt5  # type: ignore
        return mt5
    except Exception as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(f"MetaTrader5 package unavailable: {exc}") from exc


def _iso(timestamp: int) -> str:
    return datetime.fromtimestamp(int(timestamp), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _candle(symbol: str, timeframe: str, c) -> Candle:
    return Candle(
        symbol=symbol,
        timeframe=timeframe,
        timestamp=_iso(c["time"]),
        open=float(c["open"]),
        high=float(c["high"]),
        low=float(c["low"]),
        close=float(c["close"]),
        # copy_rates_from_pos returns numpy records: no dict-style .get().
        volume=float(c["tick_volume"]),
        source="MT5",
        is_closed=True,
        quality={"stale": False, "spread_valid": True},
    )


def _candle_dict(c: Candle) -> dict[str, Any]:
    return asdict(c)


def _json_default(o):
    if is_dataclass(o):
        return asdict(o)
    if isinstance(o, set):
        return sorted(o)
    return str(o)


def _open(symbol: str):
    mt5 = _mt5()
    if not mt5.initialize():
        raise RuntimeError(f"initialize failed: {mt5.last_error()}")
    info = mt5.symbol_info(symbol)
    if info is None:
        mt5.shutdown()
        raise RuntimeError(f"unknown symbol {symbol}: {mt5.last_error()}")
    return mt5, info


def _fetch(symbol: str, timeframes: Sequence[str], count: int) -> tuple[list[Candle], dict[str, list[Candle]]]:
    """Fetch all requested timeframes inside a single MT5 session."""
    mt5, info = _open(symbol)
    try:
        first: list[Candle] = []
        by_tf: dict[str, list[Candle]] = {}
        for tf in timeframes:
            if tf not in TIMEFRAMES:
                raise RuntimeError(f"unsupported timeframe {tf}")
            rates = mt5.copy_rates_from_pos(symbol, getattr(mt5, TIMEFRAMES[tf]), 0, count)
            if rates is None or len(rates) == 0:
                raise RuntimeError(f"no rates for {symbol} {tf}: {mt5.last_error()}")
            candles = [_candle(symbol, tf, c) for c in rates]
            by_tf[tf] = candles
            if not first:
                first = candles
        return first, by_tf
    finally:
        mt5.shutdown()


def fetch_candles(symbol: str, timeframe: str = "M1", count: int = 300, with_analysis: bool = False) -> dict:
    candles, _ = _fetch(symbol, [timeframe], count)
    result: dict[str, Any] = {
        "symbol": symbol,
        "timeframe": timeframe,
        "count": len(candles),
        "candles": [_candle_dict(c) for c in candles],
    }
    if with_analysis:
        result["analysis"] = analyze(candles)
    return result


def fetch_mtf(symbol: str, timeframes: Sequence[str], count: int = 300) -> dict:
    _, by_tf = _fetch(symbol, timeframes, count)
    result: dict[str, Any] = {
        "symbol": symbol,
        "timeframes": {
            tf: {"count": len(candles), "candles": [_candle_dict(c) for c in candles],
                 "analysis": analyze(candles)}
            for tf, candles in by_tf.items()
        },
        "mtf": analyze_mtf(by_tf),
    }
    return result


def account_info() -> dict:
    mt5 = _mt5()
    if not mt5.initialize():
        raise RuntimeError(f"initialize failed: {mt5.last_error()}")
    try:
        a = mt5.account_info()
        if a is None:
            raise RuntimeError(f"no account: {mt5.last_error()}")
        return {"login": a.login, "balance": a.balance, "equity": a.equity,
                "currency": a.currency, "leverage": a.leverage, "margin_free": a.margin_free}
    finally:
        mt5.shutdown()


def history(days: int = 30, symbol: str | None = None) -> dict:
    """Closed MT5 positions as journal entries. Read-only."""
    mt5 = _mt5()
    if not mt5.initialize():
        raise RuntimeError(f"initialize failed: {mt5.last_error()}")
    try:
        to = datetime.now(timezone.utc)
        frm = to - timedelta(days=max(1, int(days)))
        deals = mt5.history_deals_get(frm, to) or []
        orders = mt5.history_orders_get(frm, to) or []
        if symbol:
            deals = [d for d in deals if getattr(d, "symbol", "") == symbol]
        specs = {}
        for name in sorted({getattr(d, "symbol", "") for d in deals if getattr(d, "symbol", "")}):
            info = mt5.symbol_info(name)
            if info is not None:
                specs[name] = spec_from_symbol_info(info)
        trades = pair_deals(deals)
        entries = to_journal(trades, orders, specs)
        return {"days": days, "symbol": symbol, "trades": len(trades),
                "count": len(entries), "entries": entries}
    finally:
        mt5.shutdown()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--symbol", default="EURUSD")
    p.add_argument("--timeframe", default="M1", choices=list(TIMEFRAMES))
    p.add_argument("--count", type=int, default=300)
    p.add_argument("--analyze", action="store_true")
    p.add_argument("--mtf", nargs="?", const="H1,M15,M5", default=None,
                   help="comma-separated timeframes (default H1,M15,M5)")
    p.add_argument("--account", action="store_true")
    p.add_argument("--history", nargs="?", const=30, type=int, default=None,
                   help="closed MT5 positions as journal entries, N days (default 30)")
    p.add_argument("--history-symbol", default=None)
    a = p.parse_args(argv)

    try:
        if a.history is not None:
            result = history(a.history, a.history_symbol)
        elif a.account:
            result = account_info()
        elif a.mtf:
            tfs = [t.strip().upper() for t in a.mtf.split(",") if t.strip()]
            result = fetch_mtf(a.symbol, tfs, a.count)
        else:
            result = fetch_candles(a.symbol, a.timeframe, a.count, with_analysis=a.analyze)
    except Exception as exc:  # always emit valid JSON so the C++ producer can report it
        result = {"error": str(exc)}

    print(json.dumps(result, default=_json_default))
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
