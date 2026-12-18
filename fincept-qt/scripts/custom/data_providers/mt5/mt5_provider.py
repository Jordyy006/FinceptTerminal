"""Read-only MetaTrader 5 data provider.

Level 1 (this file): candles, ticks, symbol info, account info.
Level 2 (positions/orders): read-only.
Level 3 (order send): NOT implemented here — disabled by default.

Output is one JSON object on stdout. Three modes:

    python mt5_provider.py --symbol EURUSD --timeframe M1 --count 200
    python mt5_provider.py --symbol EURUSD --timeframe M1 --analyze
    python mt5_provider.py --symbol EURUSD --mtf H4,H1,M15,M5,M1

`--analyze` adds the deterministic SMC snapshot for that timeframe.
`--mtf` fetches several timeframes in one MT5 session and adds the
multi-timeframe confluence report. The forming bar is kept for display
(is_closed=false) and never fed to the SMC engine.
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

from smc import Candle, analyze, parse_timestamp  # noqa: E402
from mtf import TIMEFRAME_MINUTES, analyze_mtf  # noqa: E402
from overlay import provisional_overlay  # noqa: E402

_JOURNAL_DIR = _CUSTOM_ROOT / "trading_engines" / "journal"
if str(_JOURNAL_DIR) not in sys.path:
    sys.path.insert(0, str(_JOURNAL_DIR))

_AI_DIR = _CUSTOM_ROOT / "ai_agents"
if str(_AI_DIR) not in sys.path:
    sys.path.insert(0, str(_AI_DIR))

from market_context import instrument_category  # noqa: E402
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


def _candle(symbol: str, timeframe: str, c, as_of: datetime) -> Candle:
    opened = datetime.fromtimestamp(int(c["time"]), tz=timezone.utc)
    duration = TIMEFRAME_MINUTES.get(timeframe.upper(), 0)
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
        # The last rate is the bar still forming: it must never confirm SMC.
        is_closed=(opened + timedelta(minutes=duration) <= as_of) if duration else True,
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
    if not info.visible:
        mt5.symbol_select(symbol, True)
    return mt5, info


def _fetch(symbol: str, timeframes: Sequence[str], count: int,
           as_of: datetime | None = None) -> tuple[list[Candle], dict[str, list[Candle]]]:
    """Fetch all requested timeframes inside a single MT5 session.

    Every candle carries a real `is_closed` flag; the forming bar is kept for
    display but must be filtered before any SMC analysis.
    """
    as_of = as_of or datetime.now(timezone.utc)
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
            candles = [_candle(symbol, tf, c, as_of) for c in rates]
            by_tf[tf] = candles
            if not first:
                first = candles
        return first, by_tf
    finally:
        mt5.shutdown()


def _split(candles: Sequence[Candle]) -> tuple[list[Candle], Candle | None]:
    """(closed candles, forming candle or None). The forming bar is last."""
    closed = [c for c in candles if c.is_closed]
    forming = next((c for c in reversed(candles) if not c.is_closed), None)
    return closed, forming


def fetch_candles(symbol: str, timeframe: str = "M1", count: int = 300,
                  with_analysis: bool = False, as_of: datetime | None = None) -> dict:
    as_of = as_of or datetime.now(timezone.utc)
    candles, _ = _fetch(symbol, [timeframe], count, as_of)
    closed, forming = _split(candles)
    result: dict[str, Any] = {
        "symbol": symbol,
        "timeframe": timeframe,
        "as_of": _iso(as_of.timestamp()),
        "count": len(candles),
        "closed_count": len(closed),
        "candles": [_candle_dict(c) for c in candles],
        "forming": _candle_dict(forming) if forming else None,
    }
    if with_analysis:
        # Analysis sees closed candles only; the forming bar is display-only.
        result["analysis"] = analyze(closed)
        result["provisional"] = provisional_overlay(closed, forming)
    return result


def fetch_mtf(symbol: str, timeframes: Sequence[str], count: int = 300,
              as_of: datetime | None = None) -> dict:
    as_of = as_of or datetime.now(timezone.utc)
    _, by_tf = _fetch(symbol, timeframes, count, as_of)
    closed_by_tf = {}
    per_tf = {}
    for tf, rows in by_tf.items():
        closed, forming = _split(rows)
        closed_by_tf[tf] = closed
        per_tf[tf] = {
            "count": len(closed),
            "forming": forming is not None,
            "last_closed": closed[-1].timestamp if closed else None,
            "analysis": analyze(closed) if closed else None,
            "provisional": provisional_overlay(closed, forming),
        }
    return {
        "symbol": symbol,
        "as_of": _iso(as_of.timestamp()),
        "timeframes": per_tf,
        # One decision instant for all timeframes (see mtf.align_timeframes).
        "mtf": analyze_mtf(closed_by_tf, as_of=as_of),
    }


def fetch_mtf_many(symbols: Sequence[str], timeframes: Sequence[str], count: int = 300,
                   as_of: datetime | None = None) -> dict:
    """MTF for several symbols inside ONE MT5 session.

    The monitoring service watches N instruments; one process per instrument
    would saturate PythonRunner (3 concurrent slots). The whole watchlist
    shares a single initialize()/shutdown(), and each symbol is isolated: one
    failure lands in `errors` while the others still return.
    """
    as_of = as_of or datetime.now(timezone.utc)
    mt5 = _mt5()
    if not mt5.initialize():
        raise RuntimeError(f"initialize failed: {mt5.last_error()}")
    out: dict[str, Any] = {}
    errors: dict[str, str] = {}
    try:
        for symbol in symbols:
            try:
                info = mt5.symbol_info(symbol)
                if info is None:
                    raise RuntimeError(f"unknown symbol {symbol}: {mt5.last_error()}")
                if not info.visible:
                    mt5.symbol_select(symbol, True)
                closed_by_tf = {}
                per_tf = {}
                for tf in timeframes:
                    if tf not in TIMEFRAMES:
                        raise RuntimeError(f"unsupported timeframe {tf}")
                    rates = mt5.copy_rates_from_pos(symbol, getattr(mt5, TIMEFRAMES[tf]), 0, count)
                    if rates is None or len(rates) == 0:
                        raise RuntimeError(f"no rates for {symbol} {tf}: {mt5.last_error()}")
                    rows = [_candle(symbol, tf, c, as_of) for c in rates]
                    closed, forming = _split(rows)
                    closed_by_tf[tf] = closed
                    per_tf[tf] = {
                        "count": len(closed),
                        "forming": forming is not None,
                        "last_closed": closed[-1].timestamp if closed else None,
                        "analysis": analyze(closed) if closed else None,
                        "provisional": provisional_overlay(closed, forming),
                        # Published on smc:candle so the monitor can build a
                        # Validator context without another MT5 round trip.
                        "candles": [_candle_dict(c) for c in closed],
                    }
                out[symbol] = {"symbol": symbol, "as_of": _iso(as_of.timestamp()),
                               "timeframes": per_tf,
                               "mtf": analyze_mtf(closed_by_tf, as_of=as_of)}
            except Exception as exc:  # isolate one instrument
                errors[symbol] = f"{type(exc).__name__}: {exc}"
    finally:
        mt5.shutdown()
    return {"as_of": _iso(as_of.timestamp()), "count": len(out),
            "symbols": out, "errors": errors}


def _sg(row, key, default=None):
    return row.get(key, default) if isinstance(row, dict) else getattr(row, key, default)


def _symbol_row(s) -> dict:
    """Normalized instrument record. Pure, so it is unit-testable without MT5."""
    name = str(_sg(s, "name", "") or "")
    description = str(_sg(s, "description", "") or "")
    return {
        "name": name,
        "description": description,
        "path": str(_sg(s, "path", "") or ""),
        "visible": bool(_sg(s, "visible", False)),
        "currency_base": str(_sg(s, "currency_base", "") or ""),
        "currency_profit": str(_sg(s, "currency_profit", "") or ""),
        "digits": int(_sg(s, "digits", 0) or 0),
        "point": float(_sg(s, "point", 0.0) or 0.0),
        "trade_contract_size": float(_sg(s, "trade_contract_size", 0.0) or 0.0),
        "trade_tick_size": float(_sg(s, "trade_tick_size", 0.0) or 0.0),
        "trade_tick_value": float(_sg(s, "trade_tick_value", 0.0) or 0.0),
        "volume_min": float(_sg(s, "volume_min", 0.0) or 0.0),
        "volume_max": float(_sg(s, "volume_max", 0.0) or 0.0),
        "volume_step": float(_sg(s, "volume_step", 0.0) or 0.0),
        "trade_mode": int(_sg(s, "trade_mode", 0) or 0),
        # Same classifier as the Market Context Engine: one source of truth.
        "category": instrument_category(f"{name} {description}"),
    }


def server_offset_minutes(server_epoch_s: float, utc_now_epoch_s: float) -> float:
    """MT5 server clock minus UTC in minutes, from epoch seconds.

    Measured at poll time from a tick timestamp against the local UTC
    clock. MT5 timestamp semantics are broker/terminal specific (MQL5
    docs say UTC, practitioner reports say broker server time): never
    assume, never apply globally (Deriv measured 0 on 2026-12-10 for
    that terminal/date only).
    """
    return (float(server_epoch_s) - float(utc_now_epoch_s)) / 60.0


_PROBE_PREFERRED = ("EURUSD", "GBPUSD", "XAUUSD", "Volatility 75 Index")
_PROBE_MAX_SCAN = 50


def _probe_order(names):
    """Preferred liquid names first (if present), then the rest in order."""
    seen = set()
    ordered = []
    for name in _PROBE_PREFERRED:
        if name in names and name not in seen:
            ordered.append(name)
            seen.add(name)
    for name in names:
        if name not in seen:
            ordered.append(name)
            seen.add(name)
    return ordered


def _server_offset(mt5) -> dict:
    """Bounded scan for a fresh tick (read-only, no symbol_select).

    Tries preferred symbols first, then visible symbols in catalog order,
    up to _PROBE_MAX_SCAN tick probes. A stale tick never yields
    server_offset_min; when nothing fresh is found, the most recent tick
    seen is reported with its age. Never raises.
    """
    try:
        rows = mt5.symbols_get(group="*") or []
        visible = [_sg(s, "name", "") for s in rows
                   if bool(_sg(s, "visible", False))]
        now_utc = datetime.now(timezone.utc).timestamp()
        best = None
        probes = 0
        for symbol_name in _probe_order(visible):
            if probes >= _PROBE_MAX_SCAN:
                break
            probes += 1
            tick = mt5.symbol_info_tick(symbol_name)
            t = _sg(tick, "time", 0) if tick is not None else 0
            if not t:
                continue
            age_s = now_utc - float(t)
            candidate = {"server_offset_symbol": symbol_name,
                         "server_offset_tick_epoch": int(t),
                         "server_offset_tick_age_s": round(age_s, 1),
                         "server_offset_measured_utc": _iso(int(now_utc))}
            if abs(age_s) <= 300:
                candidate["server_offset_min"] = server_offset_minutes(t, now_utc)
                candidate["server_time_utc"] = _iso(t)
                return candidate
            if best is None or abs(age_s) < abs(best["server_offset_tick_age_s"]):
                best = candidate
        return best or {}
    except Exception:
        return {}


def symbols(group: str = "*", visible_only: bool = False) -> dict:
    """Full MT5 instrument catalog of the connected server (read-only).

    Does NOT call symbol_select(): Market Watch stays untouched.
    """
    mt5 = _mt5()
    if not mt5.initialize():
        raise RuntimeError(f"initialize failed: {mt5.last_error()}")
    try:
        rows = mt5.symbols_get(group=group)
        if rows is None:
            raise RuntimeError(f"symbols_get failed: {mt5.last_error()}")
        catalog = [_symbol_row(s) for s in rows
                   if not visible_only or bool(_sg(s, "visible", False))]
        catalog.sort(key=lambda row: row["name"])
        return {"count": len(catalog), "group": group, "visible_only": visible_only,
                "as_of": _iso(datetime.now(timezone.utc).timestamp()), "symbols": catalog,
                **_server_offset(mt5)}
    finally:
        mt5.shutdown()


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
    _args = list(sys.argv[1:]) if argv is None else list(argv)
    if "--order-mgr" in _args:
        _tools = str(Path(__file__).resolve().parents[2] / "tools")
        if _tools not in sys.path:
            sys.path.insert(0, _tools)
        import order_manager
        rest = [a for a in _args if a != "--order-mgr"]
        return order_manager.main(rest)
    if "--demo-exec" in _args:
        _tools = str(Path(__file__).resolve().parents[2] / "tools")
        if _tools not in sys.path:
            sys.path.insert(0, _tools)
        import demo_executor
        rest = [a for a in _args if a != "--demo-exec"]
        return demo_executor.main(rest)
    if "--feasibility" in _args:
        _tools = str(Path(__file__).resolve().parents[2] / "tools")
        if _tools not in sys.path:
            sys.path.insert(0, _tools)
        import feasibility_table
        rest = [a for a in _args if a != "--feasibility"]
        return feasibility_table.main(rest)
    if "--paper-trade" in _args:
        _tools = str(Path(__file__).resolve().parents[2] / "tools")
        if _tools not in sys.path:
            sys.path.insert(0, _tools)
        import paper_trade_tracker
        rest = [a for a in _args if a != "--paper-trade"]
        return paper_trade_tracker.main(rest)
    if "--validation-collect" in _args:
        # PRE-FNCPT-002 validation forward collection (locked 002-S
        # perimeter), delegated to tools/validation_collect.py.
        _tools = str(Path(__file__).resolve().parents[2] / "tools")
        if _tools not in sys.path:
            sys.path.insert(0, _tools)
        import validation_collect
        rest = [a for a in _args if a != "--validation-collect"]
        return validation_collect.main(rest)
    if "--calibration-collect" in _args:
        # PRE-FNCPT-002 G2 live collection, delegated to the audited
        # driver in tools/ (read-only copy_rates_range via the adapter;
        # fail-closed when MT5 is not connected). See
        # tools/run_calibration_collect.py and PRE-FNCPT-002_FROZEN.md.
        _tools = str(Path(__file__).resolve().parents[2] / "tools")
        if _tools not in sys.path:
            sys.path.insert(0, _tools)
        import run_calibration_collect
        return run_calibration_collect.main()
    p = argparse.ArgumentParser()
    p.add_argument("--symbol", default="EURUSD")
    p.add_argument("--timeframe", default="M1", choices=list(TIMEFRAMES))
    p.add_argument("--count", type=int, default=300)
    p.add_argument("--analyze", action="store_true")
    p.add_argument("--mtf", nargs="?", const="H4,H1,M15,M5,M1", default=None,
                   help="comma-separated timeframes (default H4,H1,M15,M5,M1)")
    p.add_argument("--mtf-batch", action="store_true",
                   help="MTF for several symbols in ONE session; JSON list on stdin")
    p.add_argument("--as-of", default=None,
                   help="UTC decision instant (ISO-8601); defaults to now")
    p.add_argument("--account", action="store_true")
    p.add_argument("--symbols", action="store_true", help="list the MT5 instrument catalog")
    p.add_argument("--group", default="*", help="MT5 symbol group filter for --symbols")
    p.add_argument("--visible-only", action="store_true",
                   help="only instruments visible in Market Watch")
    p.add_argument("--history", nargs="?", const=30, type=int, default=None,
                   help="closed MT5 positions as journal entries, N days (default 30)")
    p.add_argument("--history-symbol", default=None)
    a = p.parse_args(argv)
    as_of = parse_timestamp(a.as_of) if a.as_of else None

    try:
        if a.history is not None:
            result = history(a.history, a.history_symbol)
        elif a.symbols:
            result = symbols(a.group, a.visible_only)
        elif a.account:
            result = account_info()
        elif a.mtf_batch:
            raw = sys.stdin.read().strip()
            request = json.loads(raw) if raw else []
            if isinstance(request, dict):
                batch_symbols = [str(s) for s in request.get("symbols") or []]
                raw_tfs = request.get("timeframes") or a.mtf or "H4,H1,M15,M5,M1"
            else:
                batch_symbols = [str(s) for s in request]
                raw_tfs = a.mtf or "H4,H1,M15,M5,M1"
            batch_tfs = [t.strip().upper() for t in str(raw_tfs).split(",") if t.strip()]
            result = fetch_mtf_many(batch_symbols, batch_tfs, a.count, as_of)
        elif a.mtf:
            tfs = [t.strip().upper() for t in a.mtf.split(",") if t.strip()]
            result = fetch_mtf(a.symbol, tfs, a.count, as_of)
        else:
            result = fetch_candles(a.symbol, a.timeframe, a.count, with_analysis=a.analyze,
                                   as_of=as_of)
    except Exception as exc:  # always emit valid JSON so the C++ producer can report it
        result = {"error": str(exc)}

    print(json.dumps(result, default=_json_default))
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
