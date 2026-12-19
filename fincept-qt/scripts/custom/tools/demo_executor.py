#!/usr/bin/env python3
"""Guarded demo executor (FQI-002-11 Lot B hardening; D-6a draft bounds).

Manual script only: launched by the decider, one intent at a time, no
connection to scanner/Monitor/agents, no automatic loop. SIMULATION IS
THE DEFAULT: a real send requires --confirm-demo AND the environment
variable FINCEPT_DEMO_EXEC_CONFIRM=1 AND a caller-supplied --intent-id.

Fail-closed guard chain (all before any send):
  1. terminal path from --terminal-path or env FINCEPT_MT5_TERMINAL_PATH
     (no hardcoded default; missing -> refusal with a clear message);
  2. kill switch (file or FINCEPT_DEMO_KILL=1) blocks SENDS (closes on
     explicit request still allowed - they reduce risk);
  3. account trade_mode must equal the package DEMO constant, and the
     login/server must be in the env whitelists
     (FINCEPT_DEMO_ALLOWED_LOGINS / _SERVERS; empty whitelist refuses);
  4. symbol must be in FINCEPT_DEMO_ALLOWED_SYMBOLS;
  5. terminal connected + trade_allowed; fresh tick (<= max age);
     spread <= max points; coherent SL/TP beyond stops AND freeze level;
  6. sizing on ALLOCATED capital (risk_sizing) incl. volume caps;
  7. realized daily PnL of THIS system (magic-filtered OUT deals) above
     the daily-loss limit;
  8. caps: one open position per symbol, max simultaneous positions;
  9. idempotency: intent-id already present in a (pending) order or
     open position comment for this magic -> refuse, never resend.
     Timeouts/errors never retry automatically either.

Journal (intent BEFORE send, result after) goes to the path in env
FINCEPT_DEMO_JOURNAL (required for real sends; rotation at 1 MB).
Entries never contain the login. No order_calc_* calls anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
TOOLS = HERE.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import risk_sizing  # noqa: E402

MAGIC = 20261217
COMMENT_PREFIX = "FQI2-"
INTENT_RE = re.compile(r"^[A-Za-z0-9-]{4,24}$")
TRADE_RETCODE_DONE = 10009
JOURNAL_ROTATE_BYTES = 1_000_000

RETCODE_BEHAVIOR = {
    10009: "done: filled; reconcile position by ticket/magic",
    10010: "partial fill: position exists partially; do NOT resend, close manually by ticket",
    10004: "requote: rejected, no order; reprice only on a fresh explicit intent",
    10006: "rejected by broker: no order; investigate, never auto-retry",
    10016: "invalid stops: levels too close (stops/freeze level); recompute on a fresh ticket",
    10017: "invalid volume: sizing vs broker constraints; refuse, do not round up",
    10018: "too many pending/open orders conflicts: wait for state to settle, never resend blindly",
    10019: "insufficient funds for this sizing on allocated capital",
    10030: "unsupported filling mode for this symbol",
}


class Refusal(Exception):
    pass


def _env_list(name):
    raw = os.environ.get(name, "")
    return [v.strip() for v in raw.split(",") if v.strip()]


def resolve_journal(explicit=None):
    path = explicit or os.environ.get("FINCEPT_DEMO_JOURNAL")
    return Path(path) if path else None


def journal(path: Path, entry: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > JOURNAL_ROTATE_BYTES:
        rotated = path.with_suffix(".jsonl.1")
        rotated.unlink(missing_ok=True)
        path.rename(rotated)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")


def assert_demo(mt5) -> object:
    acc = mt5.account_info()
    if acc is None:
        raise Refusal("account_info unavailable")
    expected = int(getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 2))
    if int(getattr(acc, "trade_mode", -1)) != expected:
        raise Refusal(f"account is not DEMO (trade_mode={getattr(acc, 'trade_mode', None)}, "
                      f"demo constant={expected})")
    return acc


def check_whitelists(acc, symbol):
    logins = _env_list("FINCEPT_DEMO_ALLOWED_LOGINS")
    if not logins:
        raise Refusal("FINCEPT_DEMO_ALLOWED_LOGINS is empty/unset (fail-closed)")
    if str(getattr(acc, "login", "")) not in logins:
        raise Refusal("account login not in FINCEPT_DEMO_ALLOWED_LOGINS")
    servers = _env_list("FINCEPT_DEMO_ALLOWED_SERVERS")
    if not servers:
        raise Refusal("FINCEPT_DEMO_ALLOWED_SERVERS is empty/unset (fail-closed)")
    if str(getattr(acc, "server", "")) not in servers:
        raise Refusal("account server not in FINCEPT_DEMO_ALLOWED_SERVERS")
    symbols = _env_list("FINCEPT_DEMO_ALLOWED_SYMBOLS")
    if symbol not in symbols:
        raise Refusal(f"symbol {symbol} not in FINCEPT_DEMO_ALLOWED_SYMBOLS")


def today_system_pnl(mt5, magic=MAGIC):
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
    # symbol_info.filling_mode is a BITMASK (1=FOK, 2=IOC); order
    # type_filling is an enum (FOK=0, IOC=1, RETURN=2). Verified live
    # 2026-12-18: RETURN to an IOC-only symbol returns retcode 10030.
    mode = int(getattr(info, "filling_mode", 0) or 0)
    if mode & 1:
        return 0
    if mode & 2:
        return 1
    return 2


def system_positions(mt5, magic=MAGIC):
    try:
        positions = mt5.positions_get() or ()
    except Exception:
        return None
    return [p for p in positions if int(getattr(p, "magic", -1)) == magic]


def check_idempotency(mt5, intent_id):
    comment = COMMENT_PREFIX + intent_id
    try:
        positions = mt5.positions_get() or ()
        orders = mt5.orders_get() or ()
    except Exception as exc:
        raise Refusal(f"cannot verify idempotency (state query failed): {exc}") from exc
    for obj in list(positions) + list(orders):
        if int(getattr(obj, "magic", -1)) == MAGIC and \
                intent_id in str(getattr(obj, "comment", "")):
            raise Refusal(f"intent {intent_id} already sent (comment {comment!r} found); "
                          "refusing to resend")
    return comment


def preflight(mt5, *, symbol, side, stop, target, capital_allocated,
              risk_pct, confirm_demo, kill_switch_path, max_positions=1,
              max_volume=None, max_spread_points=5000, max_tick_age_s=60,
              daily_limit_pct=2.0):
    env_confirmed = os.environ.get("FINCEPT_DEMO_EXEC_CONFIRM") == "1"
    simulation = not (confirm_demo and env_confirmed)
    if os.environ.get("FINCEPT_DEMO_KILL") == "1":
        raise Refusal("kill switch set via FINCEPT_DEMO_KILL=1")
    if kill_switch_path and Path(kill_switch_path).exists():
        raise Refusal(f"kill switch present: {kill_switch_path}")
    acc = assert_demo(mt5)
    check_whitelists(acc, symbol)
    term = mt5.terminal_info()
    if term is None or not term.connected or not term.trade_allowed:
        raise Refusal("terminal not connected or trading not allowed")
    info = mt5.symbol_info(symbol)
    if info is None:
        raise Refusal(f"unknown symbol {symbol}")
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        raise Refusal(f"no tick for {symbol}")
    tick_age = time.time() - float(getattr(tick, "time", 0) or 0)
    if tick_age > max_tick_age_s:
        raise Refusal(f"stale tick (age {tick_age:.0f}s > {max_tick_age_s}s)")
    spread_points = (float(tick.ask) - float(tick.bid)) / float(info.point)
    if spread_points > max_spread_points:
        raise Refusal(f"spread {spread_points:.0f} pts exceeds max {max_spread_points}")
    entry = float(tick.ask) if side > 0 else float(tick.bid)
    if entry <= 0:
        raise Refusal("non-positive tick price")
    if side > 0 and not (stop < entry < target):
        raise Refusal("incoherent long levels: need stop < entry < target")
    if side < 0 and not (target < entry < stop):
        raise Refusal("incoherent short levels: need target < entry < stop")
    point = float(info.point)
    min_dist = max(float(getattr(info, "stops_level", 0) or 0),
                   float(getattr(info, "freeze_level", 0) or 0)) * point
    if min_dist > 0 and min(abs(entry - stop), abs(target - entry)) < min_dist:
        raise Refusal(f"levels inside broker stops/freeze level "
                      f"({min_dist:.5f} price units); broker would reject 10016")
    positions = system_positions(mt5)
    if positions is None:
        raise Refusal("cannot verify open positions (state query failed)")
    if any(p.symbol == symbol for p in positions):
        raise Refusal(f"a system position is already open on {symbol} (one per symbol)")
    if len(positions) >= max_positions:
        raise Refusal(f"max simultaneous system positions reached ({max_positions})")
    sizing = risk_sizing.size_position(
        capital_allocated=capital_allocated, equity=float(acc.equity),
        risk_pct=risk_pct, entry_price=entry, stop_price=stop,
        tick_size=float(info.trade_tick_size),
        tick_value=float(info.trade_tick_value),
        vol_min=float(info.volume_min), vol_step=float(info.volume_step),
        vol_max=float(info.volume_max))
    if not sizing.ok:
        raise Refusal(f"sizing refused: {sizing.reason}")
    if max_volume is not None and sizing.lots > max_volume:
        raise Refusal(f"sized volume {sizing.lots} exceeds cap {max_volume}")
    pnl = today_system_pnl(mt5)
    if pnl is None:
        raise Refusal("cannot verify today's system PnL (history unavailable)")
    if not risk_sizing.daily_loss_ok(pnl, capital_allocated, float(acc.equity),
                                     daily_limit_pct):
        raise Refusal(f"daily loss limit breached on allocated capital (pnl={pnl:.2f})")
    return acc, info, tick, sizing, simulation


def execute_demo(mt5, *, symbol, side, stop, target, capital_allocated=1000.0,
                 risk_pct=0.25, confirm_demo=False, intent_id=None,
                 max_positions=1, max_volume=None, max_spread_points=5000,
                 max_tick_age_s=60, daily_limit_pct=2.0,
                 journal_path=None, kill_switch_path=None) -> dict:
    side = +1 if side > 0 else -1
    acc, info, tick, sizing, simulation = preflight(
        mt5, symbol=symbol, side=side, stop=stop, target=target,
        capital_allocated=capital_allocated, risk_pct=risk_pct,
        confirm_demo=confirm_demo, kill_switch_path=kill_switch_path,
        max_positions=max_positions, max_volume=max_volume,
        max_spread_points=max_spread_points, max_tick_age_s=max_tick_age_s,
        daily_limit_pct=daily_limit_pct)
    jpath = resolve_journal(journal_path)
    if not simulation:
        if not intent_id or not INTENT_RE.match(str(intent_id)):
            raise Refusal("real send requires --intent-id matching ^[A-Za-z0-9-]{4,24}$")
        if jpath is None:
            raise Refusal("real send requires a journal path "
                          "(--journal or env FINCEPT_DEMO_JOURNAL)")
        comment = check_idempotency(mt5, str(intent_id))
    else:
        comment = COMMENT_PREFIX + (str(intent_id)[:20] if intent_id else "SIM")
    entry = float(tick.ask) if side > 0 else float(tick.bid)
    request = {
        "action": 1, "symbol": symbol, "volume": sizing.lots,
        "type": 0 if side > 0 else 1,
        "price": entry, "sl": float(stop), "tp": float(target),
        "deviation": 10, "magic": MAGIC, "comment": comment,
        "type_time": 0, "type_filling": _filling_mode(info),
    }
    if simulation:
        if jpath:
            journal(jpath, {"phase": "simulation", "request": request,
                            "risk_amount": sizing.risk_amount})
        return {"ok": True, "simulation": True, "request": request,
                "lots": sizing.lots}
    journal(jpath, {"phase": "intent", "request": request,
                    "risk_amount": sizing.risk_amount,
                    "effective_capital": sizing.effective_capital})
    res = mt5.order_send(request)
    retcode = None if res is None else int(getattr(res, "retcode", -1))
    result = {
        "ok": bool(res is not None and retcode == TRADE_RETCODE_DONE),
        "retcode": retcode,
        "behavior": RETCODE_BEHAVIOR.get(retcode, "unknown retcode: journal and reconcile manually, never resend blindly"),
        "order": None if res is None else int(getattr(res, "order", 0)),
        "deal": None if res is None else int(getattr(res, "deal", 0)),
        "lots": sizing.lots, "symbol": symbol, "side": side, "magic": MAGIC,
    }
    journal(jpath, {"phase": "result", **result})
    return result


def close_by_ticket(mt5, ticket, *, confirm_demo=False, journal_path=None,
                    kill_switch_path=None) -> dict:
    # Closing reduces risk: allowed even under kill switch, still manual
    # and still demo-verified. Ownership by magic is mandatory.
    if not confirm_demo:
        raise Refusal("missing --confirm-demo (explicit demo authorization required)")
    assert_demo(mt5)
    positions = mt5.positions_get(ticket=int(ticket))
    if not positions:
        raise Refusal(f"no open position with ticket {ticket}")
    pos = positions[0]
    if int(getattr(pos, "magic", -1)) != MAGIC:
        raise Refusal(f"position {ticket} does not belong to this system (magic mismatch)")
    tick = mt5.symbol_info_tick(pos.symbol)
    if tick is None:
        raise Refusal(f"no tick for {pos.symbol}")
    is_buy = int(pos.type) == 0
    request = {
        "action": 1, "symbol": pos.symbol, "volume": float(pos.volume),
        "type": 1 if is_buy else 0, "position": int(ticket),
        "price": float(tick.bid) if is_buy else float(tick.ask),
        "sl": 0.0, "tp": 0.0, "deviation": 10,
        "magic": MAGIC, "comment": "FQI002-DEMO-CLOSE",
        "type_time": 0,
        "type_filling": _filling_mode(mt5.symbol_info(pos.symbol)),
    }
    jpath = resolve_journal(journal_path)
    if jpath:
        journal(jpath, {"phase": "close_intent", "request": request})
    res = mt5.order_send(request)
    retcode = None if res is None else int(getattr(res, "retcode", -1))
    result = {"ok": bool(res is not None and retcode == TRADE_RETCODE_DONE),
              "retcode": retcode,
              "behavior": RETCODE_BEHAVIOR.get(retcode, "unknown retcode"),
              "ticket": int(ticket)}
    if jpath:
        journal(jpath, {"phase": "close_result", **result})
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--side", choices=["buy", "sell"], required=True)
    ap.add_argument("--stop", type=float, required=True)
    ap.add_argument("--target", type=float, required=True)
    ap.add_argument("--capital-allocated", type=float, required=True,
                    help="allocated capital in USD (no default: decided per session)")
    ap.add_argument("--risk-pct", type=float, required=True,
                    help="risk percent of allocated capital (no default: decided per session)")
    ap.add_argument("--confirm-demo", action="store_true")
    ap.add_argument("--intent-id", default=None)
    ap.add_argument("--close-ticket", type=int, default=None)
    ap.add_argument("--terminal-path", default=None,
                    help="terminal64.exe path (default: env FINCEPT_MT5_TERMINAL_PATH; "
                         "required - no hardcoded default)")
    ap.add_argument("--max-positions", type=int, default=1)
    ap.add_argument("--max-volume", type=float, default=None)
    ap.add_argument("--max-spread-points", type=float, default=5000)
    ap.add_argument("--max-tick-age-s", type=float, default=60)
    ap.add_argument("--journal", default=None,
                    help="default: env FINCEPT_DEMO_JOURNAL (required for real sends)")
    ap.add_argument("--kill-switch", default=None,
                    help="default: env FINCEPT_DEMO_KILL_SWITCH")
    a = ap.parse_args(argv)
    if a.confirm_demo:
        # Interactive confirmation on the operator's own terminal: the
        # executor is deliberately NOT reachable from the app provider
        # delegations (FQI-002-12), so a human at a keyboard must type it.
        if input("Type DEMO to confirm demo execution: ").strip() != "DEMO":
            print(json.dumps({"status": "REFUSED",
                              "reason": "confirmation phrase mismatch"}))
            return 2
    terminal_path = a.terminal_path or os.environ.get("FINCEPT_MT5_TERMINAL_PATH")
    if not terminal_path:
        print(json.dumps({"status": "REFUSED", "reason":
                          "no terminal path: pass --terminal-path or set "
                          "env FINCEPT_MT5_TERMINAL_PATH (no hardcoded default)"}))
        return 2
    kill_switch = a.kill_switch or os.environ.get("FINCEPT_DEMO_KILL_SWITCH")
    import MetaTrader5 as mt5
    if not mt5.initialize(path=terminal_path):
        print(json.dumps({"status": "REFUSED",
                          "reason": f"initialize failed: {mt5.last_error()}"}))
        return 2
    try:
        if a.close_ticket is not None:
            result = close_by_ticket(
                mt5, a.close_ticket, confirm_demo=a.confirm_demo,
                journal_path=resolve_journal(a.journal),
                kill_switch_path=kill_switch)
        else:
            result = execute_demo(
                mt5, symbol=a.symbol, side=+1 if a.side == "buy" else -1,
                stop=a.stop, target=a.target,
                capital_allocated=a.capital_allocated, risk_pct=a.risk_pct,
                confirm_demo=a.confirm_demo, intent_id=a.intent_id,
                max_positions=a.max_positions, max_volume=a.max_volume,
                max_spread_points=a.max_spread_points,
                max_tick_age_s=a.max_tick_age_s,
                journal_path=a.journal, kill_switch_path=kill_switch)
        print(json.dumps(result, indent=1, default=str))
        return 0 if result.get("ok") else 2
    except Refusal as exc:
        print(json.dumps({"status": "REFUSED", "reason": str(exc)}))
        return 2
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
