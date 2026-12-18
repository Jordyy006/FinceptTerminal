"""Experimental H1/H2/H3 detectors for PRE-FNCPT-002 calibration.

Definitions: FQI-002-H23_DEFINITIONS_DRAFT.md (draft v1, accepted by the
decider 2026-12-16; to be hash-frozen with this module before any
evaluation run). The SMC engine itself is unchanged (FQI-002-05 §7):
this module only reads its primitives - structure events, order blocks,
FVGs, swings, displacement - and applies causal usability guards:

- a swing at index i is usable from bar i+2 (right confirmation);
- a structure event is usable at its break bar close;
- an FVG created at i is usable from bar i+1 close;
- a displacement index uses only prior bodies (engine guarantee);
- HTF bias at bar t uses HTF bars already closed at t.

Every signal is confirmed at the close of `signal_index`; the evaluation
harness enters at the open of signal_index + 1. No I/O, no network.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from smc import (Candle, analyze, displacement, fair_value_gaps,
                 market_structure, order_blocks, parse_timestamp, swing_points)
from mtf import bias_from_structure
import timeframe_params as tp

DETECTOR_VERSION = "experimental-1.0-draft1"
ATR_PERIOD = 14
STOP_BUFFER_ATR = 0.25
MIN_STOP_ATR = 0.5
H1_OB_RECENCY = 20          # bars before a CHoCH that still count as its OB
H2_SWEEP_LOOKBACK = 3       # bars before displacement inspected for the sweep
H2_TRIGGER_WINDOW = 5       # bars after displacement to enter (draft §H2)
H2_RETRACE_FRACTION = 0.5   # of the displacement body
H3_MAX_AGE = 50             # bars from FVG creation to first touch (draft §H3)
HTF_BIAS_WINDOW = 300

TF_MINUTES = {"M15": 15, "H1": 60, "H4": 240}


@dataclass(frozen=True)
class Signal:
    detector: str
    symbol: str
    signal_index: int          # M15 bar whose close confirms the signal
    direction: int             # +1 long, -1 short
    stop_level: float
    object_id: str


def atr_series(candles: Sequence[Candle], period: int = ATR_PERIOD) -> list[Optional[float]]:
    """Simple moving average of true range; None until `period` bars exist."""
    trs: list[float] = []
    out: list[Optional[float]] = []
    for i, c in enumerate(candles):
        if i == 0:
            trs.append(c.high - c.low)
        else:
            p = candles[i - 1].close
            trs.append(max(c.high - c.low, abs(c.high - p), abs(c.low - p)))
        if len(trs) >= period:
            out.append(sum(trs[-period:]) / period)
        else:
            out.append(None)
    return out


class BiasLookup:
    """HTF bias as of any instant, from already-closed HTF bars only."""

    def __init__(self, candles: Sequence[Candle], timeframe: str,
                 window: int = HTF_BIAS_WINDOW):
        self._close_times: list[datetime] = []
        self._biases: list[str] = []
        delta = timedelta(minutes=TF_MINUTES[timeframe])
        for j in range(len(candles)):
            prefix = candles[max(0, j - window + 1):j + 1]
            self._biases.append(bias_from_structure(analyze(prefix)))
            self._close_times.append(parse_timestamp(candles[j].timestamp) + delta)

    def at(self, close_ts: datetime) -> str:
        i = bisect.bisect_right(self._close_times, close_ts) - 1
        return self._biases[i] if i >= 0 else "neutral"


def _close_ts(candles: Sequence[Candle], i: int, tf: str = "M15") -> datetime:
    return parse_timestamp(candles[i].timestamp) + timedelta(minutes=tp.minutes(tf))


def detect_h1(m15: Sequence[Candle], h1: BiasLookup, h4: BiasLookup, tf: str = "M15") -> list[Signal]:
    """CHoCH + recent OB, H4/H1 bias aligned (FQI-002-05 §1)."""
    if not m15:
        return []
    atr = atr_series(m15)
    events = market_structure(m15)
    blocks = order_blocks(m15, events)
    out: list[Signal] = []
    for ev in events:
        if ev.kind != "CHOCH" or atr[ev.index] is None:
            continue
        recency = tp.bars_for("H1", "ob_recency", tf)
        cands = [z for z in blocks if z.direction == ev.direction
                 and ev.index - recency <= z.created_index < ev.index]
        if not cands:
            continue
        ob = max(cands, key=lambda z: z.created_index)
        ts = _close_ts(m15, ev.index, tf)
        if h1.at(ts) != ev.direction or h4.at(ts) != ev.direction:
            continue
        buf = STOP_BUFFER_ATR * atr[ev.index]
        if ev.direction == "bullish":
            out.append(Signal("H1", m15[0].symbol, ev.index, +1,
                              ob.low - buf, f"choch@{ev.index}/ob@{ob.created_index}"))
        else:
            out.append(Signal("H1", m15[0].symbol, ev.index, -1,
                              ob.high + buf, f"choch@{ev.index}/ob@{ob.created_index}"))
    return out


def detect_h2(m15: Sequence[Candle], h1: BiasLookup, tf: str = "M15") -> list[Signal]:
    """Liquidity-sweep reversal (draft §H2): sweep, displacement back,
    entry on 50% retrace of the displacement body within 5 bars (else at
    expiry bar d+5). HTF filter is contrarian by construction: H1 bias
    must not align with the sweep direction. Stop beyond the sweep
    extreme plus the common buffer."""
    sweep_lookback = tp.bars_for("H2", "sweep_lookback", tf)
    trigger_window = tp.bars_for("H2", "trigger_window", tf)
    if len(m15) <= sweep_lookback + 5:
        return []
    atr = atr_series(m15)
    swings = swing_points(m15)
    out: list[Signal] = []
    for d in displacement(m15):
        c = m15[d]
        if c.close == c.open:
            continue
        long = c.close > c.open  # displacement direction = reversal direction
        lo = max(0, d - sweep_lookback)
        if long:
            refs = [s for s in swings if s.kind in ("HL", "LL") and s.index <= lo - 2]
            if not refs:
                continue
            extreme = min(x.low for x in m15[lo:d])
            if not extreme < refs[-1].price:
                continue
            if h1.at(_close_ts(m15, d, tf)) == "bearish":
                continue
            mid = (c.open + c.close) / 2.0
            trigger = None
            for j in range(d + 1, min(d + trigger_window + 1, len(m15))):
                if m15[j].close < extreme:
                    break
                if m15[j].close <= mid:
                    trigger = j
                    break
            if trigger is None:
                if d + trigger_window >= len(m15):
                    continue
                trigger = d + trigger_window
            if atr[trigger] is None:
                continue
            out.append(Signal("H2", c.symbol, trigger, +1,
                              extreme - STOP_BUFFER_ATR * atr[trigger],
                              f"sweep@{extreme:.10g}/disp@{d}"))
        else:
            refs = [s for s in swings if s.kind in ("HH", "LH") and s.index <= lo - 2]
            if not refs:
                continue
            extreme = max(x.high for x in m15[lo:d])
            if not extreme > refs[-1].price:
                continue
            if h1.at(_close_ts(m15, d, tf)) == "bullish":
                continue
            mid = (c.open + c.close) / 2.0
            trigger = None
            for j in range(d + 1, min(d + trigger_window + 1, len(m15))):
                if m15[j].close > extreme:
                    break
                if m15[j].close >= mid:
                    trigger = j
                    break
            if trigger is None:
                if d + trigger_window >= len(m15):
                    continue
                trigger = d + trigger_window
            if atr[trigger] is None:
                continue
            out.append(Signal("H2", c.symbol, trigger, -1,
                              extreme + STOP_BUFFER_ATR * atr[trigger],
                              f"sweep@{extreme:.10g}/disp@{d}"))
    return out


def detect_h3(m15: Sequence[Candle], h1: BiasLookup, h4: BiasLookup, tf: str = "M15") -> list[Signal]:
    """First mitigation of an untouched FVG in HTF-bias direction (draft §H3).

    Lifecycle: active from created_index+1; invalidated by a close beyond
    the far edge before any touch; touched (consumed) at the first bar
    whose range intersects the zone - one entry maximum per instance.
    Touch and invalidation on the same bar resolve to invalidation.
    """
    if not m15:
        return []
    atr = atr_series(m15)
    out: list[Signal] = []
    for z in fair_value_gaps(m15):
        sign = +1 if z.direction == "bullish" else -1
        # Scan from created+2: the completion candle (created+1) touches
        # the zone by construction (its extreme IS the far edge).
        for j in range(z.created_index + 2,
                       min(z.created_index + 2 + tp.bars_for("H3", "max_age", tf), len(m15))):
            c = m15[j]
            invalidated = (c.close < z.low) if sign > 0 else (c.close > z.high)
            if invalidated:
                break
            touched = c.low <= z.high and c.high >= z.low
            if touched:
                if atr[j] is None:
                    break
                ts = _close_ts(m15, j, tf)
                if h1.at(ts) == z.direction and h4.at(ts) == z.direction:
                    buf = STOP_BUFFER_ATR * atr[j]
                    stop = (z.low - buf) if sign > 0 else (z.high + buf)
                    out.append(Signal("H3", c.symbol, j, sign, stop,
                                      f"fvg@{z.created_index}:{z.direction}"))
                break  # consumed either way: one entry per FVG instance
    return out


DRIFT_WINDOW = 8
DRIFT_THRESH_ATR = 1.0
DRIFT_COOLDOWN_BARS = 20


def detect_drift(m15: Sequence[Candle], tf: str = "M15") -> list[Signal]:
    """Drift-regime persistence (FQI-002-DRIFT-SWITCH-PROTOCOL-DRAFT v1).

    Drift score S = close[t] - close[t-8]; enter in sign(S) when
    |S| > 1.0 * ATR14(M15). One signal per threshold crossing episode:
    cooldown of 20 bars after each signal (the frozen horizon), so a
    persistent regime yields spaced entries, never a stack. Stop beyond
    the 8-bar extreme +- 0.25*ATR buffer. Causal: uses bars <= t only.
    """
    window = tp.bars_for("DRIFT", "window", tf)
    cooldown = tp.bars_for("DRIFT", "cooldown", tf)
    if len(m15) <= window + 1:
        return []
    atr = atr_series(m15)
    out: list[Signal] = []
    cooldown_until = -1
    for t in range(window, len(m15)):
        if t <= cooldown_until or atr[t] is None:
            continue
        score = m15[t].close - m15[t - window].close
        if abs(score) <= DRIFT_THRESH_ATR * atr[t]:
            continue
        direction = +1 if score > 0 else -1
        seg = m15[t - window + 1:t + 1]
        buf = STOP_BUFFER_ATR * atr[t]
        stop = (min(c.low for c in seg) - buf) if direction > 0 \
            else (max(c.high for c in seg) + buf)
        out.append(Signal("DRIFT", m15[0].symbol, t, direction, stop,
                          f"drift8@{t}"))
        cooldown_until = t + cooldown
    return out


def detect_all(m15: Sequence[Candle], h1_candles: Sequence[Candle],
               h4_candles: Sequence[Candle]) -> list[Signal]:
    h1 = BiasLookup(h1_candles, "H1")
    h4 = BiasLookup(h4_candles, "H4")
    return (detect_h1(m15, h1, h4) + detect_h2(m15, h1)
            + detect_h3(m15, h1, h4))
