#!/usr/bin/env python3
"""Guarded demo executor (FQI-002-10 Lot D, decider-authorized D-6 lift).

Scope of the authorization: DEMO account only, allocated capital only.
Every guard fails closed and is checked BEFORE any order is sent:

  1. explicit --confirm-demo flag;
  2. kill-switch file must be absent;
  3. account_info().trade_mode must be DEMO (2) - real accounts refused;
  4. terminal connected and trade_allowed;
  5. coherent SL/TP around the live tick entry;
  6. sizing on ALLOCATED capital via risk_sizing (refusal propagates);
  7. realized daily PnL of THIS system (magic-filtered deals) above the
     daily-loss limit on allocated capital.

Intent is journaled before sending; the broker result after. The
executor never uses order_calc_margin/order_calc_profit/order_check:
sizing is pure arithmetic on symbol_info fields. Paper journal and
validation tranche are untouched; demo records go to
SMC-LONG-HISTORY/FINCEPT-DEMO/demo_orders.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
TOOLS = HERE.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import risk_sizing  # noqa: E402

MAGIC = 20261217
COMMENT = "FQI002-DEMO"
TRADE_RETCODE_DONE = 10009


class Refusal(Exception):
    pass


def root_dir() -> Path:
    for parent in HERE.parents:
        if (parent / "SMC-LONG-HISTORY").is_dir():
            return parent / "SMC-LONG-HISTORY"
    return HERE.parents[5] / "SMC-LONG-HISTORY"


def journal(path: Path, entry: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")


def assert_demo(mt5) -> object:
    acc = mt5.account_info()
    if acc is None:
        raise Refusal("account_info unavailable")
    # Compare against the PACKAGE's own constant: builds differ in the
    # numeric enum (verified live: this package DEMO=0, REAL=2).
    expected = int(getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 2))
    if int(getattr(acc, "trade_mode", -1)) != expected:
        raise Refusal(f"account is not DEMO (trade_mode={getattr(acc, 'trade_mode', None)}, "
                      f"demo constant={expected})")
    return acc


def today_system_pnl(mt5, magic=MAGIC):
    """Realized PnL today for this system's deals only (OUT deals)."""
    now = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        deals = mt5.history_deals_get(now, now + timedelta(days=1))
    except Exception:
        return None
    if deals is None:
        return None
    total = 0.0
    for d in deals:
        if int(getattr(d, "magic", -1)) != magic:
            continue
        if int(getattr(d, "entry", -1)) != 1:  # 1 = OUT (realized)
            continue
        total += float(d.profit) + float(d.commission) + float(d.swap)
    return total


def _filling_mode(info) -> int:
    # symbol_info.filling_mode is a BITMASK of allowed modes
    # (1=FOK, 2=IOC); order type_filling: FOK=0, IOC=1, RETURN=2.
    # Verified live 2026-12-18: sending RETURN to an IOC-only symbol
    # returns retcode 10030 (unsupported filling mode).
    mode = int(getattr(info, "filling_mode", 0) or 0)
    if mode & 1:
        return 0  # FOK
    if mode & 2:
        return 1  # IOC
    return 2      # RETURN (exchange-style fallback)


def preflight(mt5, *, symbol, side, stop, target, capital_allocated,
              risk_pct, confirm_demo, kill_switch_path):
    """All guards + sizing. Returns (account, info, ticks, sizing)."""
    if not confirm_demo:
        raise Refusal("missing --confirm-demo (explicit demo authorization required)")
    if kill_switch_path and Path(kill_switch_path).exists():
        raise Refusal(f"kill switch present: {kill_switch_path}")
    acc = assert_demo(mt5)
    term = mt5.terminal_info()
    if term is None or not term.connected or not term.trade_allowed:
        raise Refusal("terminal not connected or trading not allowed")
    info = mt5.symbol_info(symbol)
    if info is None:
        raise Refusal(f"unknown symbol {symbol}")
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        raise Refusal(f"no tick for {symbol}")
    entry = float(tick.ask) if side > 0 else float(tick.bid)
    if entry <= 0:
        raise Refusal("non-positive tick price")
    if side > 0 and not (stop < entry < target):
        raise Refusal("incoherent long levels: need stop < entry < target")
    if side < 0 and not (target < entry < stop):
        raise Refusal("incoherent short levels: need target < entry < stop")
    min_dist = float(getattr(info, "stops_level", 0) or 0) * float(info.point)
    if min_dist > 0 and min(abs(entry - stop), abs(target - entry)) < min_dist:
        raise Refusal(f"levels inside broker stops_level "
                      f"({min_dist:.5f} price units); broker would reject 10016")
    sizing = risk_sizing.size_position(
        capital_allocated=capital_allocated, equity=float(acc.equity),
        risk_pct=risk_pct, entry_price=entry, stop_price=stop,
        tick_size=float(info.trade_tick_size),
        tick_value=float(info.trade_tick_value),
        vol_min=float(info.volume_min), vol_step=float(info.volume_step),
        vol_max=float(info.volume_max))
    if not sizing.ok:
        raise Refusal(f"sizing refused: {sizing.reason}")
    pnl = today_system_pnl(mt5)
    if pnl is None:
        raise Refusal("cannot verify today's system PnL (history unavailable)")
    if not risk_sizing.daily_loss_ok(pnl, capital_allocated, float(acc.equity)):
        raise Refusal(f"daily loss limit breached on allocated capital (pnl={pnl:.2f})")
    return acc, info, tick, sizing


def execute_demo(mt5, *, symbol, side, stop, target, capital_allocated=1000.0,
                 risk_pct=0.25, confirm_demo=False, journal_path=None,
                 kill_switch_path=None) -> dict:
    side = +1 if side > 0 else -1
    _acc, info, tick, sizing = preflight(
        mt5, symbol=symbol, side=side, stop=stop, target=target,
        capital_allocated=capital_allocated, risk_pct=risk_pct,
        confirm_demo=confirm_demo, kill_switch_path=kill_switch_path)
    entry = float(tick.ask) if side > 0 else float(tick.bid)
    request = {
        "action": 1,  # TRADE_ACTION_DEAL
        "symbol": symbol,
        "volume": sizing.lots,
        "type": 0 if side > 0 else 1,  # BUY / SELL
        "price": entry,
        "sl": float(stop), "tp": float(target),
        "deviation": 10,
        "magic": MAGIC,
        "comment": COMMENT,
        "type_time": 0,  # ORDER_TIME_GTC
        "type_filling": _filling_mode(info),
    }
    if journal_path:
        journal(Path(journal_path), {"phase": "intent", "request": request,
                                     "risk_amount": sizing.risk_amount,
                                     "effective_capital": sizing.effective_capital})
    res = mt5.order_send(request)
    result = {
        "ok": bool(res is not None and int(getattr(res, "retcode", -1)) == TRADE_RETCODE_DONE),
        "retcode": None if res is None else int(getattr(res, "retcode", -1)),
        "order": None if res is None else int(getattr(res, "order", 0)),
        "deal": None if res is None else int(getattr(res, "deal", 0)),
        "lots": sizing.lots, "symbol": symbol, "side": side,
        "magic": MAGIC,
    }
    if journal_path:
        journal(Path(journal_path), {"phase": "result", **result})
    return result


def close_by_ticket(mt5, ticket, *, confirm_demo=False, journal_path=None,
                    kill_switch_path=None) -> dict:
    if not confirm_demo:
        raise Refusal("missing --confirm-demo (explicit demo authorization required)")
    if kill_switch_path and Path(kill_switch_path).exists():
        raise Refusal(f"kill switch present: {kill_switch_path}")
    assert_demo(mt5)
    positions = mt5.positions_get(ticket=int(ticket))
    if not positions:
        raise Refusal(f"no open position with ticket {ticket}")
    pos = positions[0]
    tick = mt5.symbol_info_tick(pos.symbol)
    if tick is None:
        raise Refusal(f"no tick for {pos.symbol}")
    is_buy = int(pos.type) == 0
    request = {
        "action": 1,
        "symbol": pos.symbol,
        "volume": float(pos.volume),
        "type": 1 if is_buy else 0,
        "position": int(ticket),
        "price": float(tick.bid) if is_buy else float(tick.ask),
        "sl": 0.0, "tp": 0.0, "deviation": 10,
        "magic": MAGIC, "comment": "FQI002-DEMO-CLOSE",
        "type_time": 0,
        "type_filling": _filling_mode(mt5.symbol_info(pos.symbol)),
    }
    if journal_path:
        journal(Path(journal_path), {"phase": "close_intent", "request": request})
    res = mt5.order_send(request)
    result = {"ok": bool(res is not None and int(getattr(res, "retcode", -1)) == TRADE_RETCODE_DONE),
              "retcode": None if res is None else int(getattr(res, "retcode", -1)),
              "ticket": int(ticket)}
    if journal_path:
        journal(Path(journal_path), {"phase": "close_result", **result})
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--side", choices=["buy", "sell"], required=True)
    ap.add_argument("--stop", type=float, required=True)
    ap.add_argument("--target", type=float, required=True)
    ap.add_argument("--capital-allocated", type=float, default=1000.0)
    ap.add_argument("--risk-pct", type=float, default=0.25)
    ap.add_argument("--confirm-demo", action="store_true")
    ap.add_argument("--close-ticket", type=int, default=None)
    ap.add_argument("--terminal-path", default=None,
                    help="explicit terminal64.exe path (multiple installs: "
                         "plain initialize() may attach to the wrong one)")
    demo_dir = root_dir() / "FINCEPT-DEMO"
    ap.add_argument("--journal", default=str(demo_dir / "demo_orders.jsonl"))
    ap.add_argument("--kill-switch", default=str(demo_dir / "KILL_SWITCH"))
    a = ap.parse_args(argv)
    import MetaTrader5 as mt5
    _init = mt5.initialize(path=a.terminal_path) if a.terminal_path else mt5.initialize()
    if not _init:
        print(json.dumps({"status": "REFUSED",
                          "reason": f"initialize failed: {mt5.last_error()}"}))
        return 2
    try:
        if a.close_ticket is not None:
            result = close_by_ticket(
                mt5, a.close_ticket, confirm_demo=a.confirm_demo,
                journal_path=Path(a.journal), kill_switch_path=Path(a.kill_switch))
        else:
            result = execute_demo(
                mt5, symbol=a.symbol, side=+1 if a.side == "buy" else -1,
                stop=a.stop, target=a.target,
                capital_allocated=a.capital_allocated, risk_pct=a.risk_pct,
                confirm_demo=a.confirm_demo, journal_path=Path(a.journal),
                kill_switch_path=Path(a.kill_switch))
        print(json.dumps(result, indent=1, default=str))
        return 0 if result.get("ok") else 2
    except Refusal as exc:
        print(json.dumps({"status": "REFUSED", "reason": str(exc)}))
        return 2
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
