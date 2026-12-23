#!/usr/bin/env python3
"""Bounded automatic DEMO runner (D-6a-AUTO signed 2026-12-19).

MANUAL TERMINAL ONLY. This file is deliberately absent from every
app/provider delegation: it is launched by the decider in their own
terminal, never by Finset, the MCP, the Monitor, the scanner or agents.

Each session REQUIRES explicit --capital-allocated and --risk-pct
(no defaults), the interactive DEMO phrase, --confirm-demo, and the
environment confirmations. The loop then, per cycle:
  1. checks kill switch / daily-loss / cumulative-drawdown stops on
     ALLOCATED capital (system_pnl over magic-filtered deals);
  2. reads closed M5 bars for Drift Switch 10/20/30 (read-only);
  3. runs detect_drift(tf="M5") with the frozen protocol parameters;
  4. for a fresh signal (intent-id = symbol+signal_ts), plans through
     OrderManager (validate -> submit) - the guarded executor applies
     every preflight refusal and journals intent before sending;
  5. reconciles (ghost/missing positions) and stops on any divergence.
Stops are checked before every send; a breach ends the session (the
process exits, nothing is left running in the background).

No rentability is claimed: Drift has no validation read yet. This is a
supervised demo execution tool under the signed bounds, nothing more.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
TOOLS = HERE.parent
SMC = HERE.parents[1] / "trading_engines" / "smc"
for p in (str(TOOLS), str(SMC)):
    if p not in sys.path:
        sys.path.insert(0, p)

import demo_executor as ex  # noqa: E402
import order_manager as om  # noqa: E402
import smc_experimental as x  # noqa: E402
import system_pnl as sp  # noqa: E402
from smc import Candle  # noqa: E402

SYMBOLS = ["Drift Switch Index 10", "Drift Switch Index 20",
           "Drift Switch Index 30"]
TF = "M5"
BARS = 1200          # >= window(24) + horizon(60) + warmup, with margin
POLL_SECONDS = 30
DAILY_LIMIT_PCT = 2.0
CUMULATIVE_LIMIT_PCT = 10.0


def fetch_closed(mt5, symbol, tf, count):
    const = getattr(mt5, f"TIMEFRAME_{tf}")
    try:
        mt5.symbol_select(symbol, True)
    except Exception:
        pass
    rates = mt5.copy_rates_from_pos(symbol, const, 0, count)
    if rates is None:
        raise RuntimeError(f"no rates for {symbol} {tf}: {mt5.last_error()}")
    step = {"M5": 5, "M15": 15}.get(tf, 5)
    now = datetime.now(timezone.utc)
    out = []
    def _f(c, name):
        try:
            return c[name]
        except Exception:
            return getattr(c, name)

    for c in rates:
        ts = datetime.fromtimestamp(int(_f(c, "time")), tz=timezone.utc)
        from datetime import timedelta
        closed = ts + timedelta(minutes=step) <= now
        out.append(Candle(symbol, tf, ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          float(_f(c, "open")), float(_f(c, "high")),
                          float(_f(c, "low")), float(_f(c, "close")),
                          volume=float(_f(c, "tick_volume")),
                          is_closed=closed))
    return [c for c in out if c.is_closed]


def run_session(mt5, *, capital_allocated, risk_pct, cycles, journal_path,
                kill_switch_path):
    mgr = om.OrderManager(journal_path, mt5=mt5)
    acc = ex.assert_demo(mt5)
    equity = float(acc.equity)
    sent = 0
    for cycle in range(1, cycles + 1):
        if kill_switch_path and Path(kill_switch_path).exists():
            return {"status": "STOPPED", "reason": "kill switch", "sent": sent}
        if os.environ.get("FINCEPT_DEMO_KILL") == "1":
            return {"status": "STOPPED", "reason": "FINCEPT_DEMO_KILL=1", "sent": sent}
        deals = sp.fetch_system_deals(mt5)
        if deals is None:
            return {"status": "STOPPED",
                    "reason": "cannot read system deals (fail-closed)", "sent": sent}
        allowed, reason = sp.stop_state(
            pnl_today=sp.realized_pnl(
                [d for d in deals if _today(d)]),
            pnl_cumulative=sp.realized_pnl(deals),
            capital_allocated=capital_allocated, equity=equity,
            daily_limit_pct=DAILY_LIMIT_PCT,
            cumulative_limit_pct=CUMULATIVE_LIMIT_PCT)
        if not allowed:
            return {"status": "STOPPED", "reason": reason, "sent": sent}
        rec = mgr.reconcile()
        if not rec["ok"]:
            return {"status": "STOPPED", "reason": f"reconciliation: {rec['problems']}",
                    "sent": sent}
        for symbol in SYMBOLS:
            try:
                bars = fetch_closed(mt5, symbol, TF, BARS)
            except RuntimeError:
                continue
            sigs = x.detect_drift(bars, tf=TF)
            if not sigs:
                continue
            sig = sigs[-1]
            if sig.signal_index < len(bars) - 3:
                continue  # only act on a just-confirmed signal (last 3 closes)
            intent_id = f"{symbol.replace(' ', '')}-{bars[sig.signal_index].timestamp[:16]}"
            intent_id = "".join(ch if ch.isalnum() or ch == "-" else "-"
                                for ch in intent_id)[:24]
            if intent_id in mgr.intents:
                continue
            mgr.plan(intent_id, {
                "symbol": symbol, "side": sig.direction,
                "stop": sig.stop_level,
                "target": bars[sig.signal_index].close
                          + sig.direction * 2.0 * abs(bars[sig.signal_index].close - sig.stop_level),
                "capital_allocated": capital_allocated, "risk_pct": risk_pct,
            })
            mgr.validate(intent_id, capital_allocated=capital_allocated,
                         equity=equity)
            if mgr.intents[intent_id]["state"] != "validated":
                continue
            try:
                mgr.submit(intent_id, confirm_demo=True,
                           kill_switch_path=kill_switch_path)
                sent += 1
            except ex.Refusal:
                continue  # executor refused: journaled, loop continues
        print(json.dumps({"cycle": cycle, "sent_total": sent,
                          "status": "running"}), flush=True)
        if cycle < cycles:
            time.sleep(POLL_SECONDS)
    return {"status": "DONE", "cycles": cycles, "sent": sent}


def _today(deal):
    t = getattr(deal, "time", 0)
    try:
        dt = datetime.fromtimestamp(int(t), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return False
    return dt.date() == datetime.now(timezone.utc).date()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--capital-allocated", type=float, required=True,
                    help="allocated capital USD, decided per session (no default)")
    ap.add_argument("--risk-pct", type=float, required=True,
                    help="risk percent per trade (no default: decided per session)")
    ap.add_argument("--cycles", type=int, default=20,
                    help="max polling cycles this session (bounded run)")
    ap.add_argument("--confirm-demo", action="store_true")
    ap.add_argument("--terminal-path", default=None,
                    help="default: env FINCEPT_MT5_TERMINAL_PATH (required)")
    ap.add_argument("--journal", default=None,
                    help="default: env FINCEPT_DEMO_JOURNAL (required)")
    ap.add_argument("--kill-switch", default=None,
                    help="default: env FINCEPT_DEMO_KILL_SWITCH")
    a = ap.parse_args(argv)
    if not a.confirm_demo:
        print(json.dumps({"status": "REFUSED",
                          "reason": "missing --confirm-demo (D-6a-AUTO signed bounds)"}))
        return 2
    if os.environ.get("FINCEPT_DEMO_EXEC_CONFIRM") != "1":
        print(json.dumps({"status": "REFUSED",
                          "reason": "FINCEPT_DEMO_EXEC_CONFIRM=1 required in this terminal"}))
        return 2
    if input("Type AUTO to confirm bounded automatic DEMO session: ").strip() != "AUTO":
        print(json.dumps({"status": "REFUSED",
                          "reason": "confirmation phrase mismatch"}))
        return 2
    terminal_path = a.terminal_path or os.environ.get("FINCEPT_MT5_TERMINAL_PATH")
    journal_path = a.journal or os.environ.get("FINCEPT_DEMO_JOURNAL")
    kill_switch = a.kill_switch or os.environ.get("FINCEPT_DEMO_KILL_SWITCH")
    if not terminal_path:
        print(json.dumps({"status": "REFUSED",
                          "reason": "terminal path required (--terminal-path or env FINCEPT_MT5_TERMINAL_PATH)"}))
        return 2
    if not journal_path:
        print(json.dumps({"status": "REFUSED",
                          "reason": "journal path required (--journal or env FINCEPT_DEMO_JOURNAL)"}))
        return 2
    import MetaTrader5 as mt5
    if not mt5.initialize(path=terminal_path):
        print(json.dumps({"status": "REFUSED",
                          "reason": f"initialize failed: {mt5.last_error()}"}))
        return 2
    try:
        result = run_session(
            mt5, capital_allocated=a.capital_allocated, risk_pct=a.risk_pct,
            cycles=a.cycles, journal_path=Path(journal_path),
            kill_switch_path=kill_switch)
        print(json.dumps(result, indent=1, default=str))
        return 0
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
