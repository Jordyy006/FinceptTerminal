#!/usr/bin/env python3
"""Paper-trade tracker for H3 (no orders, no money - D-6 intact).

Runs the locked H3 detector on live (read-only) MT5 data and journals
SIMULATED fills with the frozen harness costs. Nothing here places,
modifies or checks an order; it only reads rates with copy_rates_from_pos.

Each invocation (idempotent, safe to re-run any time):
  1. fetch closed H4/H1/M15 bars for the tracked symbols;
  2. detect H3 signals; for every NEW signal (key: symbol+signal bar
     timestamp) whose next bar exists, open a paper position at that
     bar's open (same geometry as the frozen harness: stop from the
     detector + 0.25*ATR buffer, target 2R, horizon 20 M15 bars,
     min stop 0.5*ATR, cost_R>0.15 excluded);
  3. walk open positions over the bars since entry: gap > stop > target,
     time exit at horizon; close and append to the durable journal;
  4. print a JSON summary (open positions, closed stats).

State lives outside the validation tranche (never pollutes it):
  <root>/SMC-LONG-HISTORY/PRE-FNCPT-002-paper/state.json
  <root>/SMC-LONG-HISTORY/PRE-FNCPT-002-paper/trades.jsonl
"""

from __future__ import annotations

import argparse
import bisect
import json
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
CUSTOM = HERE.parents[1]
SMC_DIR = CUSTOM / "trading_engines" / "smc"
for p in (str(SMC_DIR),):
    if p not in sys.path:
        sys.path.insert(0, p)

import smc_experimental as x  # noqa: E402
from mtf import bias_from_structure  # noqa: E402
from smc import Candle, analyze, parse_timestamp  # noqa: E402

DEFAULT_SYMBOLS = ["Volatility 75 (1s) Index"]
TF_MINUTES = x.TF_MINUTES
HORIZON = 20
TARGET_R = 2.0
COMMISSION_R = 0.02
SLIP_FRACTION = 0.25
COST_GUARD = 0.15
MIN_STOP_ATR = 0.5
BIAS_WINDOW = 300


def root_dir() -> Path:
    for parent in HERE.parents:
        if (parent / "SMC-LONG-HISTORY").is_dir():
            return parent / "SMC-LONG-HISTORY"
    return HERE.parents[5] / "SMC-LONG-HISTORY"


STATE_DIR = root_dir() / "PRE-FNCPT-002-paper"


class BiasLookup:
    """HTF bias as of an instant, from already-closed HTF bars only."""

    def __init__(self, candles, timeframe):
        self.candles = candles
        delta = timedelta(minutes=TF_MINUTES[timeframe])
        self.close_times = [parse_timestamp(c.timestamp) + delta for c in candles]
        self.cache: dict[int, str] = {}

    def at(self, ts: datetime) -> str:
        j = bisect.bisect_right(self.close_times, ts) - 1
        if j < 0:
            return "neutral"
        if j not in self.cache:
            prefix = self.candles[max(0, j - BIAS_WINDOW + 1):j + 1]
            self.cache[j] = bias_from_structure(analyze(prefix))
        return self.cache[j]


def fetch_candles(mt5, symbol, timeframe, count):
    const = getattr(mt5, f"TIMEFRAME_{timeframe}")
    try:
        mt5.symbol_select(symbol, True)
    except Exception:
        pass
    rates = mt5.copy_rates_from_pos(symbol, const, 0, count)
    if rates is None:
        raise RuntimeError(f"no rates for {symbol} {timeframe}: {mt5.last_error()}")
    rows = []
    for c in rates:
        rows.append(Candle(
            symbol, timeframe,
            datetime.fromtimestamp(int(c["time"]), tz=timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
            float(c["open"]), float(c["high"]), float(c["low"]),
            float(c["close"]), volume=float(c["tick_volume"])))
    return rows, [int(c["spread"]) for c in rates]


def load_state():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = STATE_DIR / "state.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"processed": {}, "open": []}


def save_state(state):
    (STATE_DIR / "state.json").write_text(
        json.dumps(state, indent=1, default=str), encoding="utf-8")


def append_journal(entries):
    if not entries:
        return
    with (STATE_DIR / "trades.jsonl").open("a", encoding="utf-8") as fh:
        for e in entries:
            fh.write(json.dumps(e, default=str) + "\n")


def journal_stats():
    path = STATE_DIR / "trades.jsonl"
    if not path.exists():
        return {"n": 0, "mean_net_r": 0.0, "win_rate": 0.0}
    rs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rs.append(json.loads(line)["net_r"])
    if not rs:
        return {"n": 0, "mean_net_r": 0.0, "win_rate": 0.0}
    return {"n": len(rs), "mean_net_r": sum(rs) / len(rs),
            "win_rate": sum(1 for r in rs if r > 0) / len(rs)}


def close_position(pos, m15_by_ts, now_ts):
    """Exit over the frozen horizon window [entry, entry+20 bars).

    Mirrors calibration_eval.simulate exactly (Lot B equivalence is
    unit-tested): the entry bar IS evaluated (fills happen at its open,
    stop/target are checked over its range), gap fills at the open,
    intrabar stop before target, time exit at the last window close.
    """
    entry_ts = datetime.fromisoformat(pos["entry_ts"].replace("Z", "+00:00"))
    end = entry_ts + timedelta(minutes=15 * HORIZON)
    window = [c for c in m15_by_ts
              if entry_ts <= parse_timestamp(c.timestamp) < end]
    direction = pos["direction"]
    for c in window:
        if direction > 0:
            if c.open <= pos["stop"]:
                return {"exit_ts": c.timestamp, "exit_price": c.open, "reason": "gap_stop"}
            if c.open >= pos["target"]:
                return {"exit_ts": c.timestamp, "exit_price": c.open, "reason": "gap_target"}
            if c.low <= pos["stop"]:
                return {"exit_ts": c.timestamp, "exit_price": pos["stop"], "reason": "stop"}
            if c.high >= pos["target"]:
                return {"exit_ts": c.timestamp, "exit_price": pos["target"], "reason": "target"}
        else:
            if c.open >= pos["stop"]:
                return {"exit_ts": c.timestamp, "exit_price": c.open, "reason": "gap_stop"}
            if c.open <= pos["target"]:
                return {"exit_ts": c.timestamp, "exit_price": c.open, "reason": "gap_target"}
            if c.high >= pos["stop"]:
                return {"exit_ts": c.timestamp, "exit_price": pos["stop"], "reason": "stop"}
            if c.low <= pos["target"]:
                return {"exit_ts": c.timestamp, "exit_price": pos["target"], "reason": "target"}
    if window:
        last = window[-1]
        return {"exit_ts": last.timestamp, "exit_price": last.close, "reason": "time"}
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--detector", choices=["h3", "drift"], default="h3")
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--tickets", action="store_true",
                    help="also print ready-to-place DEMO tickets (manual, human-in-the-loop)")
    ap.add_argument("--risk-pct", type=float, default=0.25,
                    help="risk per ticket in %% of account balance (frozen rule: 0.25)")
    a = ap.parse_args(argv)
    if a.symbols is None:
        a.symbols = ",".join(
            ["Drift Switch Index 10", "Drift Switch Index 20",
             "Drift Switch Index 30"] if a.detector == "drift" else DEFAULT_SYMBOLS)
    symbols = [s.strip() for s in a.symbols.split(",") if s.strip()]
    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        print(json.dumps({"status": "REFUSED", "reason": f"MetaTrader5 unavailable: {exc}"}))
        return 2
    if not mt5.initialize():
        print(json.dumps({"status": "REFUSED", "reason": f"initialize failed: {mt5.last_error()}"}))
        return 2
    try:
        state = load_state()
        opened, closed = [], []
        tickets = []
        for symbol in symbols:
            m15, spreads = fetch_candles(mt5, symbol, "M15", 800)
            h1, _ = fetch_candles(mt5, symbol, "H1", 400)
            h4, _ = fetch_candles(mt5, symbol, "H4", 400)
            med_spread = float(statistics.median(spreads)) if spreads else 0.0
            info = mt5.symbol_info(symbol)
            point = float(info.point) if info else 0.0
            atr = x.atr_series(m15)
            h1b, h4b = BiasLookup(h1, "H1"), BiasLookup(h4, "H4")
            done = set(state["processed"].get(symbol, []))
            signals = (x.detect_drift(m15) if a.detector == "drift"
                       else x.detect_h3(m15, h1b, h4b))
            by_ts = {c.timestamp: i for i, c in enumerate(m15)}
            for sig in signals:
                key = m15[sig.signal_index].timestamp
                if key in done or sig.signal_index + 1 >= len(m15):
                    continue
                a_ = atr[sig.signal_index]
                if a_ is None:
                    continue
                entry_bar = m15[sig.signal_index + 1]
                entry = entry_bar.open
                risk = abs(entry - sig.stop_level)
                if risk < MIN_STOP_ATR * a_:
                    done.add(key)
                    continue
                spread_price = med_spread * point
                cost_r = spread_price / risk + COMMISSION_R
                if cost_r > COST_GUARD:
                    done.add(key)
                    continue
                pos = {
                    "id": f"{symbol}|{key}", "symbol": symbol, "detector": sig.detector,
                    "direction": sig.direction,
                    "signal_ts": key, "entry_ts": entry_bar.timestamp,
                    "entry_price": entry, "stop": sig.stop_level,
                    "target": entry + sig.direction * TARGET_R * risk,
                    "risk": risk, "cost_r": cost_r,
                    "slip_r": 2 * SLIP_FRACTION * spread_price / risk,
                    "object_id": sig.object_id,
                }
                state["open"].append(pos)
                opened.append(pos)
                done.add(key)
            state["processed"][symbol] = sorted(done)
            if a.tickets and signals:
                last_sig = max(signals, key=lambda s: s.signal_index)
                c = m15[-1]
                entry = c.close
                risk = abs(entry - last_sig.stop_level)
                acc = mt5.account_info()
                balance = float(acc.balance) if acc is not None else 0.0
                risk_amount = balance * a.risk_pct / 100.0
                tick_value = float(getattr(info, "trade_tick_value", 0.0) or 0.0) if info else 0.0
                tick_size = float(getattr(info, "trade_tick_size", 0.0) or 0.0) if info else 0.0
                vol_min = float(getattr(info, "volume_min", 0.01) or 0.01) if info else 0.01
                vol_step = float(getattr(info, "volume_step", 0.01) or 0.01) if info else 0.01
                vol_max = float(getattr(info, "volume_max", 100.0) or 100.0) if info else 100.0
                lots = None
                if risk > 0 and tick_size > 0 and tick_value > 0 and risk_amount > 0:
                    per_lot = risk / tick_size * tick_value
                    if per_lot > 0:
                        raw = risk_amount / per_lot
                        lots = max(vol_min, min(vol_max, (raw // vol_step) * vol_step))
                tickets.append({
                    "symbol": symbol,
                    "side": "BUY" if last_sig.direction > 0 else "SELL",
                    "signal_ts": m15[last_sig.signal_index].timestamp,
                    "entry_ref_market": entry,
                    "sl": round(last_sig.stop_level, 5),
                    "tp_2R": round(entry + last_sig.direction * TARGET_R * risk, 5),
                    "risk_price": round(risk, 5),
                    "lots_for_risk_pct": None if lots is None else round(lots, 2),
                    "risk_pct": a.risk_pct,
                    "balance_used": balance,
                    "mode": "DEMO MANUAL ONLY - the software places no order (D-6)",
                })
            m15_by_ts = m15
            still_open = []
            for pos in state["open"]:
                if pos["symbol"] != symbol:
                    still_open.append(pos)
                    continue
                exit_ = close_position(pos, m15_by_ts, m15[-1].timestamp)
                if exit_ is None:
                    still_open.append(pos)
                    continue
                gross = pos["direction"] * (exit_["exit_price"] - pos["entry_price"]) / pos["risk"]
                net = gross - pos["cost_r"] - pos["slip_r"]
                closed.append({**pos, **exit_, "gross_r": gross, "net_r": net})
            state["open"] = still_open
        append_journal(closed)
        save_state(state)
        summary = {
            "status": "OK", "opened_now": len(opened), "closed_now": len(closed),
            "open_positions": len(state["open"]),
            "journal": journal_stats(),
            "out_dir": str(STATE_DIR),
        }
        if a.tickets:
            summary["tickets"] = tickets
        print(json.dumps(summary, indent=1))
        return 0
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
