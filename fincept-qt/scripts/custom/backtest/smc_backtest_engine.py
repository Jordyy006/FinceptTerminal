"""SMC historical backtest engine.

Deterministic, read-only and MT5-injectable so it runs both inside the terminal
(PythonRunner/MCP) and in plain unit tests.

Pipeline
    loader      paginated MT5 rates -> closed candles only, deduped, sorted,
                gap-aware, content-hashed
    replay      one UTC `as_of` at a time; each timeframe exposes only candles
                closed at that instant (bisect, no future data)
    snapshots   cached per timeframe on a documented rolling window, and the
                MTF confluence is only recomputed when a snapshot signature
                changes
    state       IDLE -> CONTEXT_READY -> SETUP_FORMING -> CONFIRMED ->
                ENTRY_EXECUTED -> CLOSED | INVALIDATED
    entry       only when analyze_mtf() returns VALID (the gate)
    risk        0.25 % of equity by default, via risk.size_position with the
                instrument's real tick size/value
    exit        structural M15 stop + frozen buffer, TP = 2R, SL checked before
                TP inside a bar (no ticks available)

Honesty rules
    * commission is not guessed: net P&L excludes it unless --fees-per-lot is
      given, and every trade says whether costs were verified;
    * swap is an estimate from symbol_info and is labelled as such;
    * tick_value is used exactly as MT5 reports it, even when unusual;
    * the SMC confluence is a rule-based heuristic, not a statistical edge.

    python smc_backtest_engine.py --symbol "Volatility 75 Index" --dry-run
    python smc_backtest_engine.py --symbol "Volatility 75 Index" --run --checkpoint bt.json
    python smc_backtest_engine.py --load-data dataset.json --run
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

_CUSTOM_ROOT = Path(__file__).resolve().parents[1]
for _sub in ("trading_engines/smc", "trading_engines/backtesting", "trading_engines/journal",
             "trading_engines/risk", "data_providers/mt5"):
    _p = str(_CUSTOM_ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from advanced import monte_carlo, walk_forward  # noqa: E402
from mtf import TIMEFRAME_MINUTES, analyze_mtf, candle_close_time  # noqa: E402
from performance import performance  # noqa: E402
from risk import RiskLimits, size_position  # noqa: E402
from smc import Candle, analyze, session_of  # noqa: E402

MAX_BARS_PER_CALL = 50000
DEFAULT_TIMEFRAMES = ("H4", "H1", "M15", "M5", "M1")
MT5_TIMEFRAME_NAMES = {
    "M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15",
    "M30": "TIMEFRAME_M30", "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4",
    "D1": "TIMEFRAME_D1", "W1": "TIMEFRAME_W1", "MN": "TIMEFRAME_MN1",
}


# ---------------------------------------------------------------------------
# Instrument specifics
# ---------------------------------------------------------------------------


@dataclass
class InstrumentSpec:
    symbol: str
    point: float = 0.0
    digits: int = 0
    tick_size: float = 0.0
    tick_value: float = 0.0
    contract_size: float = 0.0
    volume_min: float = 0.0
    volume_max: float = 0.0
    volume_step: float = 0.0
    spread_points: float = 0.0
    swap_long: float = 0.0
    swap_short: float = 0.0
    swap_mode: int = 0

    @classmethod
    def from_symbol_info(cls, info, symbol: str = "") -> "InstrumentSpec":
        get = (lambda k, d=0: info.get(k, d)) if isinstance(info, dict) else (lambda k, d=0: getattr(info, k, d))
        return cls(
            symbol=symbol or get("name", ""),
            point=float(get("point", 0.0) or 0.0),
            digits=int(get("digits", 0) or 0),
            tick_size=float(get("trade_tick_size", 0.0) or 0.0),
            tick_value=float(get("trade_tick_value", 0.0) or 0.0),
            contract_size=float(get("trade_contract_size", 0.0) or 0.0),
            volume_min=float(get("volume_min", 0.0) or 0.0),
            volume_max=float(get("volume_max", 0.0) or 0.0),
            volume_step=float(get("volume_step", 0.0) or 0.0),
            spread_points=float(get("spread", 0) or 0),
            swap_long=float(get("swap_long", 0.0) or 0.0),
            swap_short=float(get("swap_short", 0.0) or 0.0),
            swap_mode=int(get("swap_mode", 0) or 0),
        )

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


def _utc_iso(timestamp: int) -> str:
    return datetime.fromtimestamp(int(timestamp), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _row_to_candle(symbol: str, timeframe: str, row, as_of: datetime) -> Candle:
    opened = datetime.fromtimestamp(int(row["time"]), tz=timezone.utc)
    duration = TIMEFRAME_MINUTES.get(timeframe.upper(), 0)
    return Candle(
        symbol=symbol, timeframe=timeframe, timestamp=_utc_iso(row["time"]),
        open=float(row["open"]), high=float(row["high"]), low=float(row["low"]),
        close=float(row["close"]), volume=float(row["tick_volume"]),
        source="MT5", is_closed=(opened + timedelta(minutes=duration) <= as_of) if duration else True,
    )


def _dataset_hash(symbol: str, timeframe: str, rows) -> str:
    h = hashlib.sha256()
    h.update(f"{symbol}|{timeframe}\n".encode())
    for row in rows:
        h.update(f"{int(row['time'])}|{row['open']}|{row['high']}|{row['low']}|{row['close']}\n".encode())
    return h.hexdigest()


def _gaps(candles, timeframe: str) -> list[dict]:
    expected = TIMEFRAME_MINUTES.get(timeframe.upper(), 0) * 60
    if expected <= 0 or len(candles) < 2:
        return []
    out = []
    for prev, cur in zip(candles, candles[1:]):
        delta = int((_parse(cur.timestamp) - _parse(prev.timestamp)).total_seconds())
        if delta > expected * 1.5:
            day = _parse(prev.timestamp).date()
            weekend = any((day + timedelta(days=i)).weekday() >= 5
                          for i in range(0, max(1, delta // 86400) + 1))
            out.append({"from": prev.timestamp, "to": cur.timestamp, "seconds": delta,
                        "missing_bars": max(0, delta // expected - 1), "weekend": weekend})
    return out


def _parse(timestamp: str) -> datetime:
    text = timestamp[:-1] + "+00:00" if timestamp.endswith("Z") else timestamp
    dt = datetime.fromisoformat(text)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def load_history(symbol: str, timeframes, bars_per_tf: int, rates_fn,
                 as_of: datetime | None = None,
                 page_size: int = MAX_BARS_PER_CALL) -> tuple[dict, dict]:
    """Paginated load. `rates_fn(symbol, timeframe, pos, count)` -> rows or None."""
    as_of = as_of or datetime.now(timezone.utc)
    data, meta = {}, {}
    for tf in timeframes:
        rows, seen, pos = [], set(), 0
        while len(rows) < bars_per_tf:
            want = min(max(1, page_size), bars_per_tf - len(rows))
            batch = rates_fn(symbol, tf, pos, want)
            if batch is None or len(batch) == 0:
                break
            added = 0
            for row in batch:
                ts = int(row["time"])
                if ts in seen:
                    continue
                seen.add(ts)
                rows.append(row)
                added += 1
            pos += len(batch)
            if added == 0:
                break  # a source that repeats the same page would loop forever
            if len(batch) < want:
                break  # reached the oldest available bar
        rows.sort(key=lambda r: int(r["time"]))
        candles = [_row_to_candle(symbol, tf, r, as_of) for r in rows]
        closed = [c for c in candles if c.is_closed]
        data[tf] = closed
        meta[tf] = {
            "count": len(closed),
            "forming_dropped": len(candles) - len(closed),
            "first": closed[0].timestamp if closed else None,
            "last": closed[-1].timestamp if closed else None,
            "gaps": _gaps(closed, tf),
            "hash": _dataset_hash(symbol, tf, rows),
        }
    return data, meta


def save_dataset(path, symbol: str, data: dict, meta: dict, spec: InstrumentSpec | None = None) -> None:
    payload = {"symbol": symbol,
               "candles": {tf: [asdict(c) for c in rows] for tf, rows in data.items()},
               "meta": meta, "spec": spec.to_dict() if spec else None}
    Path(path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def load_dataset(path) -> tuple[str, dict, dict, InstrumentSpec | None]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    data = {tf: [Candle(**row) for row in rows] for tf, rows in payload["candles"].items()}
    spec = InstrumentSpec(**payload["spec"]) if payload.get("spec") else None
    return payload["symbol"], data, payload.get("meta", {}), spec


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------


class AsOfSeries:
    """Candles of one timeframe, addressable by UTC decision instant."""

    def __init__(self, candles):
        self.candles = list(candles)
        self.close_times = [candle_close_time(c) for c in self.candles]

    def index_at(self, as_of: datetime) -> int:
        return bisect.bisect_right(self.close_times, as_of)

    def upto(self, as_of: datetime) -> list:
        return self.candles[: self.index_at(as_of)]


class SnapshotProvider:
    """Rolling-window SMC snapshots + signature-gated MTF confluence."""

    def __init__(self, data: dict, window: int = 600, category: str = "index",
                 confluence_fn=analyze_mtf, max_cache: int = 4000):
        self.series = {tf: AsOfSeries(rows) for tf, rows in data.items()}
        self.window = max(50, int(window))
        self.category = category
        self.confluence_fn = confluence_fn
        self.max_cache = max_cache
        self._snaps: dict = {}
        self._mtf: dict = {}
        self.confluence_calls = 0

    def _slice(self, tf: str, as_of: datetime) -> list:
        s = self.series[tf]
        i = s.index_at(as_of)
        return s.candles[max(0, i - self.window):i]

    def analysis(self, tf: str, as_of: datetime):
        key = (tf, self.series[tf].index_at(as_of))
        if key not in self._snaps:
            if len(self._snaps) > self.max_cache:
                self._snaps.clear()
            candles = self._slice(tf, as_of)
            self._snaps[key] = analyze(candles) if candles else None
        return self._snaps[key]

    def _signature(self, tf: str, as_of: datetime):
        snap = self.analysis(tf, as_of)
        index = self.series[tf].index_at(as_of)
        if not snap or index == 0:
            return (tf, index, None, None, None, 0, -1, -1, 0, 0, False, False)
        bar = self.series[tf].candles[index - 1]
        last = snap["structure"][-1] if snap["structure"] else None
        displacement = snap["displacement"]
        # The last candle itself is part of the signature: a new bar (or a new
        # close/high/low) can change zone interaction even when no new SMC
        # event was detected. Without it the confluence cache returned a stale
        # verdict.
        return (tf, index, bar.close, bar.high, bar.low,
                len(snap["structure"]), last.index if last else -1,
                displacement[-1] if displacement else -1,
                len(snap["order_blocks"]), len(snap["fvgs"]),
                snap["liquidity"]["swept_high"], snap["liquidity"]["swept_low"])

    def snapshot(self, as_of: datetime):
        signature = tuple(self._signature(tf, as_of) for tf in self.series)
        if signature not in self._mtf:
            if len(self._mtf) > self.max_cache:
                self._mtf.clear()
            by_tf = {tf: self._slice(tf, as_of) for tf in self.series}
            by_tf = {tf: rows for tf, rows in by_tf.items() if rows}
            self.confluence_calls += 1
            self._mtf[signature] = self.confluence_fn(
                by_tf, as_of=as_of, category=self.category) if by_tf else None
        return self._mtf[signature]


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


STATES = ("IDLE", "CONTEXT_READY", "SETUP_FORMING", "CONFIRMED",
          "ENTRY_EXECUTED", "CLOSED", "INVALIDATED")


@dataclass
class BacktestConfig:
    symbol: str = "Volatility 75 Index"
    timeframes: tuple = DEFAULT_TIMEFRAMES
    start_balance: float = 10000.0
    risk_pct: float = 0.25
    sl_buffer_points: float = 10.0
    tp_r: float = 2.0
    window: int = 600
    warmup_bars: int = 100
    step: int = 1
    max_steps: int = 0
    dry_run: bool = False
    fee_per_lot: float | None = None
    category: str = "synthetic"

    def to_dict(self) -> dict:
        row = asdict(self)
        row["timeframes"] = list(self.timeframes)
        return row


@dataclass
class Position:
    side: str
    entry: float
    stop: float
    target: float
    volume: float
    entry_index: int
    entry_time: str
    risk_money: float
    spread_points: float


@dataclass
class EngineState:
    cursor: int = 0
    trades: list = field(default_factory=list)
    position: Position | None = None
    pending: dict | None = None
    counters: Counter = field(default_factory=Counter)
    signals: Counter = field(default_factory=Counter)
    rejections: Counter = field(default_factory=Counter)

    def to_dict(self) -> dict:
        return {"cursor": self.cursor, "trades": self.trades,
                "position": asdict(self.position) if self.position else None,
                "pending": self.pending,
                "counters": dict(self.counters), "signals": dict(self.signals),
                "rejections": dict(self.rejections)}


class SmcBacktestEngine:
    def __init__(self, data: dict, spec: InstrumentSpec, config: BacktestConfig,
                 confluence_fn=analyze_mtf):
        self.data = data
        self.spec = spec
        self.config = config
        self.provider = SnapshotProvider(data, window=config.window, category=config.category,
                                         confluence_fn=confluence_fn)
        self.m1 = self.provider.series.get("M1").candles if "M1" in self.provider.series else []

    # ---- helpers -----------------------------------------------------
    def start_cursor(self) -> int:
        needed = max(1, int(self.config.warmup_bars))
        start_time = None
        for tf, series in self.provider.series.items():
            if len(series.candles) < needed:
                return len(self.m1)
            t = candle_close_time(series.candles[needed - 1])
            start_time = t if start_time is None else max(start_time, t)
        if start_time is None:
            return len(self.m1)
        for i, candle in enumerate(self.m1):
            if candle_close_time(candle) >= start_time:
                return i
        return len(self.m1)

    def _state_for(self, snapshot: dict) -> str:
        if not snapshot:
            return "IDLE"
        if snapshot.get("verdict") == "VALID":
            return "CONFIRMED"
        if (snapshot.get("context") or {}).get("status") == "REJECT" or \
                (snapshot.get("setup") or {}).get("status") == "REJECT":
            return "INVALIDATED"
        if (snapshot.get("setup") or {}).get("status") == "VALID":
            return "CONFIRMED"
        if (snapshot.get("context") or {}).get("status") == "VALID":
            return "SETUP_FORMING" if "M15" in (snapshot.get("timeframes") or {}) else "CONTEXT_READY"
        return "IDLE"

    def _volume(self, raw: float) -> float:
        step = self.spec.volume_step or 0.01
        vol = math.floor(raw / step) * step
        vol = round(vol, 8)
        if self.spec.volume_max:
            vol = min(vol, self.spec.volume_max)
        return vol

    def _money(self, price_distance: float, volume: float) -> float:
        """One money convention everywhere: MT5's tick math when available.

        Sizing already uses tick_size/tick_value; risk and P&L must use the same
        convention or they disagree with the position size.
        """
        if self.spec.tick_size > 0 and self.spec.tick_value > 0:
            return price_distance / self.spec.tick_size * self.spec.tick_value * volume
        return price_distance * (self.spec.contract_size or 1.0) * volume

    def money_convention(self) -> str:
        return ("tick_value" if (self.spec.tick_size > 0 and self.spec.tick_value > 0)
                else "contract_size_fallback")

    def _try_enter(self, bias: str, index: int, as_of: datetime | None = None,
                   entry_price: float | None = None) -> Position | None:
        if index <= 0 or bias not in ("bullish", "bearish"):
            return None
        bar = self.m1[index]
        as_of = as_of or candle_close_time(bar)
        m15 = self.provider.analysis("M15", as_of)
        if not m15:
            return None
        swings = m15["swings"]
        buffer = self.config.sl_buffer_points * (self.spec.point or 0.0)
        # The protocol enters at the NEXT quote, never at the signal candle close.
        entry = bar.open if entry_price is None else entry_price
        if bias == "bullish":
            levels = [s.price for s in swings if s.kind in ("HL", "LL") and s.price < entry]
            if not levels:
                return None
            stop = min(levels) - buffer
            target = entry + self.config.tp_r * (entry - stop)
        else:
            levels = [s.price for s in swings if s.kind in ("HH", "LH") and s.price > entry]
            if not levels:
                return None
            stop = max(levels) + buffer
            target = entry - self.config.tp_r * (stop - entry)
        if abs(entry - stop) <= 0:
            return None
        equity = self.config.start_balance + sum(t["pnl"] for t in self._trades_ref)
        limits = RiskLimits(max_risk_pct=self.config.risk_pct)
        sized = size_position(equity, entry, stop, limits, self.spec.tick_size, self.spec.tick_value)
        volume = self._volume(float(sized.get("volume", 0.0)))
        if volume <= 0 or volume < (self.spec.volume_min or 0):
            self._rejections_ref["volume_below_min"] += 1
            return None
        risk_money = self._money(abs(entry - stop), volume)
        return Position(
            side="buy" if bias == "bullish" else "sell",
            entry=entry, stop=stop, target=target, volume=volume,
            entry_index=index, entry_time=bar.timestamp, risk_money=risk_money,
            spread_points=self.spec.spread_points,
        )

    def _check_exit(self, position: Position, bar) -> dict | None:
        if position.side == "buy":
            hit_sl, hit_tp = bar.low <= position.stop, bar.high >= position.target
        else:
            hit_sl, hit_tp = bar.high >= position.stop, bar.low <= position.target
        if hit_sl and hit_tp:
            return {"price": position.stop, "reason": "SL_FIRST_INTRABAR"}
        if hit_sl:
            price = position.stop
            # A gap through the stop fills at the open, not at the stop.
            if (position.side == "buy" and bar.open < position.stop) or \
                    (position.side == "sell" and bar.open > position.stop):
                price = bar.open
            return {"price": price, "reason": "SL"}
        if hit_tp:
            price = position.target
            if (position.side == "buy" and bar.open > position.target) or \
                    (position.side == "sell" and bar.open < position.target):
                price = bar.open
            return {"price": price, "reason": "TP"}
        return None

    def _close_trade(self, position: Position, exit_price: float, reason: str, bar,
                     equity_before: float) -> dict:
        direction = 1.0 if position.side == "buy" else -1.0
        # Same tick convention as size_position: price distance -> money.
        gross = self._money((exit_price - position.entry) * direction, position.volume)
        spread_cost = self._money(position.spread_points * (self.spec.point or 0.0), position.volume)
        commission = (self.config.fee_per_lot or 0.0) * position.volume * 2.0
        held = max(0.0, (_parse(bar.timestamp) - _parse(position.entry_time)).total_seconds() / 86400.0)
        swap_rate = self.spec.swap_long if position.side == "buy" else self.spec.swap_short
        swap = swap_rate * position.volume * held
        net = gross - spread_cost - commission + swap
        r_multiple = net / position.risk_money if position.risk_money else 0.0
        return {
            "symbol": self.config.symbol,
            "timeframe": "M1",
            "timestamp": bar.timestamp,
            "session": session_of(bar.timestamp, self.config.category),
            "setup": "smc_mtf",
            "bias": position.side,
            "entry": position.entry,
            "stop": position.stop,
            "target": position.target,
            "risk": position.risk_money,
            "r_multiple": r_multiple,
            "executed": True,
            "exit_reason": reason,
            "followed_plan": True,
            "entry_time": position.entry_time,
            "entry_index": position.entry_index,
            "exit_time": bar.timestamp,
            "volume": position.volume,
            "pnl": net,
            "pnl_gross": gross,
            "equity_before": equity_before,
            "money_convention": self.money_convention(),
            "costs": {"spread": spread_cost, "commission": commission, "swap": swap,
                      "commission_verified": self.config.fee_per_lot is not None,
                      "swap_estimated": True},
        }

    # ---- run ---------------------------------------------------------
    def run(self, state: EngineState | None = None, checkpoint_path: str | None = None,
            checkpoint_every: int = 0) -> EngineState:
        st = state or EngineState(cursor=self.start_cursor())
        self._trades_ref = st.trades
        self._rejections_ref = st.rejections
        total = len(self.m1)
        steps = 0
        while st.cursor < total - 1:
            index = st.cursor
            bar = self.m1[index]
            as_of = candle_close_time(bar)
            evaluate = self.config.step <= 1 or index % self.config.step == 0

            # A VALID signal from the previous bar fills at THIS bar's open, the
            # next quote - never at the signal candle's close.
            if st.pending is not None and st.position is None and \
                    index > int(st.pending.get("signal_index", -1)):
                bias = st.pending.get("bias", "")
                signal_as_of = st.pending.get("as_of")
                entry_as_of = _parse(signal_as_of) if signal_as_of else as_of
                position = self._try_enter(bias, index, as_of=entry_as_of, entry_price=bar.open)
                st.pending = None
                if position:
                    st.position = position
                    st.counters["ENTRY_EXECUTED"] += 1
                    # The entry bar itself can already hit SL/TP; check it now.
                    exit_event = self._check_exit(position, bar)
                    if exit_event:
                        equity_before = self.config.start_balance + sum(t["pnl"] for t in st.trades)
                        st.trades.append(self._close_trade(position, exit_event["price"],
                                                           exit_event["reason"], bar, equity_before))
                        st.position = None
                        st.counters["CLOSED"] += 1

            if st.position is not None and index > st.position.entry_index:
                exit_event = self._check_exit(st.position, bar)
                if exit_event:
                    equity_before = self.config.start_balance + sum(t["pnl"] for t in st.trades)
                    st.trades.append(self._close_trade(st.position, exit_event["price"],
                                                       exit_event["reason"], bar, equity_before))
                    st.position = None
                    st.counters["CLOSED"] += 1

            if st.position is None and evaluate:
                snapshot = self.provider.snapshot(as_of)
                if snapshot:
                    verdict = snapshot.get("verdict", "REJECT")
                    st.signals[verdict] += 1
                    current = self._state_for(snapshot)
                    st.counters[current] += 1
                    if verdict == "VALID" and not self.config.dry_run and st.pending is None:
                        st.pending = {
                            "signal_index": index,
                            "bias": (snapshot.get("context") or {}).get("bias") or snapshot.get("bias", ""),
                            "as_of": as_of.isoformat().replace("+00:00", "Z"),
                        }
                        st.counters["SIGNAL_VALID"] += 1

            st.cursor += 1
            steps += 1
            if checkpoint_path and checkpoint_every and steps % checkpoint_every == 0:
                save_checkpoint(checkpoint_path, st)
            if self.config.max_steps and steps >= self.config.max_steps:
                break

        if st.position is not None and st.cursor >= total - 1 and self.m1:
            last = self.m1[-1]
            equity_before = self.config.start_balance + sum(t["pnl"] for t in st.trades)
            st.trades.append(self._close_trade(st.position, last.close, "END_OF_DATA", last,
                                              equity_before))
            st.position = None
        if checkpoint_path:
            save_checkpoint(checkpoint_path, st)
        return st


# ---------------------------------------------------------------------------
# Checkpoint / report
# ---------------------------------------------------------------------------


def save_checkpoint(path, state: EngineState) -> None:
    Path(path).write_text(json.dumps(state.to_dict(), ensure_ascii=False), encoding="utf-8")


def load_checkpoint(path) -> EngineState:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    position = Position(**payload["position"]) if payload.get("position") else None
    return EngineState(cursor=int(payload.get("cursor", 0)),
                       trades=payload.get("trades", []), position=position,
                       pending=payload.get("pending"),
                       counters=Counter(payload.get("counters", {})),
                       signals=Counter(payload.get("signals", {})),
                       rejections=Counter(payload.get("rejections", {})))


def split_60_20_20(trades: list[dict], start=None, end=None) -> dict:
    """Chronological split of the market period, not of the trade count.

    Boundaries are 60 % / 20 % / 20 % of [start, end] (the dataset period when
    given, otherwise the trades' own exit-time span). Trades are assigned by
    their exit time, so a quiet period can legitimately leave a segment empty.
    """
    times = [_parse(t["exit_time"]) for t in trades if t.get("exit_time")]
    start_dt = _parse(start) if start else (min(times) if times else None)
    end_dt = _parse(end) if end else (max(times) if times else None)
    if start_dt is None or end_dt is None:
        return {"train": performance([]), "validation": performance([]),
                "test": performance([])}

    span = max(0.0, (end_dt - start_dt).total_seconds())
    cut1 = start_dt + timedelta(seconds=span * 0.6)
    cut2 = start_dt + timedelta(seconds=span * 0.8)
    buckets = {"train": [], "validation": [], "test": []}
    for trade in trades:
        when = _parse(trade["exit_time"]) if trade.get("exit_time") else start_dt
        key = "train" if when < cut1 else ("validation" if when < cut2 else "test")
        buckets[key].append(trade)

    bounds = {"train": (start_dt, cut1), "validation": (cut1, cut2), "test": (cut2, end_dt)}
    out = {}
    for name, rows in buckets.items():
        out[name] = performance(rows)
        out[name]["period"] = {
            "from": bounds[name][0].isoformat().replace("+00:00", "Z"),
            "to": bounds[name][1].isoformat().replace("+00:00", "Z"),
        }
    return out


def build_report(symbol: str, spec: InstrumentSpec, config: BacktestConfig, state: EngineState,
                 data_meta: dict, provider: SnapshotProvider, elapsed_s: float = 0.0,
                 period: tuple | None = None) -> dict:
    trades = state.trades
    curve = [config.start_balance]
    for trade in trades:
        curve.append(curve[-1] + trade["pnl"])
    result = {
        "symbol": symbol,
        "spec": spec.to_dict(),
        "config": config.to_dict(),
        "dataset": data_meta,
        "elapsed_s": round(elapsed_s, 2),
        "cursor": state.cursor,
        "confluence_calls": provider.confluence_calls,
        "signals": dict(state.signals),
        "state_counts": dict(state.counters),
        "rejections": dict(state.rejections),
        "trades": trades,
        "performance": performance(trades, start_equity=config.start_balance,
                                   risk_pct=config.risk_pct),
        "segments_60_20_20": split_60_20_20(
            trades, period[0] if period else None, period[1] if period else None),
        "equity_curve": curve,
        "money_convention": ("tick_value" if (spec.tick_size > 0 and spec.tick_value > 0)
                             else "contract_size_fallback"),
        "notes": [
            "SMC confluence is a rule-based heuristic, not a statistical edge.",
            "Entries fill at the next bar's open, never at the signal candle close.",
            "SL is checked before TP inside a bar (no tick data).",
            "tick_value is used as reported by MT5, even when unusual.",
            "risk and P&L use the same tick convention as the position sizing.",
            "commission is excluded unless --fees-per-lot is given.",
            "swap is an estimate from symbol_info, not a verified statement.",
            "history depth is limited by the terminal cache.",
            "risk is sized at the configured percent of equity with the real tick size/value.",
            "the 60/20/20 split is chronological over the dataset period, not a trade count.",
            "Monte Carlo resamples per-trade returns (pnl / equity before), not R multiples; "
            "it is not a significance test.",
        ],
    }
    if len(curve) >= 20:
        result["walk_forward"] = walk_forward(curve, window=max(5, len(curve) // 5))
    if trades:
        returns = [t["pnl"] / t["equity_before"] for t in trades if t.get("equity_before")]
        if returns:
            result["monte_carlo"] = monte_carlo(returns, n_sims=5000, seed=42)
            result["monte_carlo_basis"] = "per-trade return = pnl / equity_before (not R multiples)"
    return result


# ---------------------------------------------------------------------------
# MT5 bridge + CLI
# ---------------------------------------------------------------------------


def load_from_mt5(symbol: str, timeframes, bars: int, as_of=None):
    import MetaTrader5 as mt5  # lazy: only the live path needs the package

    if not mt5.initialize():
        raise RuntimeError(f"initialize failed: {mt5.last_error()}")
    try:
        info = mt5.symbol_info(symbol)
        if info is None:
            raise RuntimeError(f"unknown symbol {symbol}: {mt5.last_error()}")
        if not info.visible:
            mt5.symbol_select(symbol, True)
        spec = InstrumentSpec.from_symbol_info(info, symbol)

        def rates(_symbol, timeframe, pos, count):
            return mt5.copy_rates_from_pos(_symbol, getattr(mt5, MT5_TIMEFRAME_NAMES[timeframe]), pos, count)

        data, meta = load_history(symbol, timeframes, bars, rates, as_of)
        return data, meta, spec
    finally:
        mt5.shutdown()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="SMC historical backtest (read-only).")
    p.add_argument("--symbol", default="Volatility 75 Index")
    p.add_argument("--timeframes", default="H4,H1,M15,M5,M1")
    p.add_argument("--bars", type=int, default=50000)
    p.add_argument("--as-of", default=None)
    p.add_argument("--load-data", default=None, help="dataset JSON from a previous run")
    p.add_argument("--save-data", default=None)
    p.add_argument("--risk-pct", type=float, default=0.25)
    p.add_argument("--start-balance", type=float, default=10000.0)
    p.add_argument("--sl-buffer-points", type=float, default=10.0)
    p.add_argument("--tp-r", type=float, default=2.0)
    p.add_argument("--window", type=int, default=600)
    p.add_argument("--warmup-bars", type=int, default=100)
    p.add_argument("--step", type=int, default=1)
    p.add_argument("--max-steps", type=int, default=0)
    p.add_argument("--fees-per-lot", type=float, default=None)
    p.add_argument("--category", default="synthetic",
                   choices=("fx", "index", "commodity", "synthetic", "crypto"),
                   help="V75 and the other Deriv indices are synthetic (default); use fx for forex")
    p.add_argument("--dry-run", action="store_true", help="count VALID signals, never enter")
    p.add_argument("--run", action="store_true", help="full simulation (otherwise dry-run)")
    p.add_argument("--checkpoint", default=None)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--checkpoint-every", type=int, default=0)
    p.add_argument("--output", default="-")
    a = p.parse_args(argv)

    timeframes = tuple(t.strip().upper() for t in a.timeframes.split(",") if t.strip())
    as_of = _parse(a.as_of) if a.as_of else None
    started = datetime.now(timezone.utc)
    try:
        if a.load_data:
            symbol, data, meta, spec = load_dataset(a.load_data)
            spec = spec or InstrumentSpec(symbol)
        else:
            symbol = a.symbol
            data, meta, spec = load_from_mt5(symbol, timeframes, a.bars, as_of)
            if a.save_data:
                save_dataset(a.save_data, symbol, data, meta, spec)

        config = BacktestConfig(
            symbol=symbol, timeframes=timeframes, start_balance=a.start_balance,
            risk_pct=a.risk_pct, sl_buffer_points=a.sl_buffer_points, tp_r=a.tp_r,
            window=a.window, warmup_bars=a.warmup_bars, step=a.step,
            max_steps=a.max_steps, dry_run=not a.run, fee_per_lot=a.fees_per_lot,
            category=a.category,
        )
        engine = SmcBacktestEngine(data, spec, config)
        state = load_checkpoint(a.checkpoint) if (a.resume and a.checkpoint) else None
        state = engine.run(state, checkpoint_path=a.checkpoint,
                           checkpoint_every=a.checkpoint_every)
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        period = (data["M1"][0].timestamp, data["M1"][-1].timestamp) if data.get("M1") else None
        report = build_report(symbol, spec, config, state, meta, engine.provider, elapsed, period)
    except Exception as exc:  # always valid JSON
        report = {"error": str(exc)}
    text = json.dumps(report, ensure_ascii=False, default=str)
    if a.output == "-":
        print(text)
    else:
        Path(a.output).write_text(text, encoding="utf-8")
        print(json.dumps({"written": a.output}))
    return 0 if "error" not in report else 1


if __name__ == "__main__":
    sys.exit(main())
