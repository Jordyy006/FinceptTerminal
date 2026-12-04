"""Deterministic Smart Money Concepts engine.

Pure functions over lists of normalized candles (see custom/README.md for the
contract). No I/O, no network — every function is unit-testable and
reproducible. This is the reference implementation; the TypeScript and Python
SMC libraries are used only to cross-check detections.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence


@dataclass(frozen=True)
class Candle:
    symbol: str
    timeframe: str
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    source: str = "MT5"
    is_closed: bool = True
    quality: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SwingPoint:
    index: int
    kind: str  # "HH" | "HL" | "LH" | "LL"
    price: float


@dataclass(frozen=True)
class Zone:
    kind: str  # "order_block" | "fvg" | "ifvg" | "breaker"
    direction: str  # "bullish" | "bearish"
    low: float
    high: float
    created_index: int
    mitigated: bool = False
    invalidated: bool = False


@dataclass(frozen=True)
class StructureEvent:
    kind: str  # "BOS" | "CHOCH"
    direction: str  # "bullish" | "bearish"
    index: int
    level: float


def swing_points(candles: Sequence[Candle], left: int = 2, right: int = 2) -> List[SwingPoint]:
    """Fractal swing highs/lows confirmed by `right` future candles."""
    out: List[SwingPoint] = []
    n = len(candles)
    for i in range(left, n - right):
        window = candles[i - left : i + right + 1]
        c = candles[i]
        is_high = all(c.high >= w.high for w in window)
        is_low = all(c.low <= w.low for w in window)
        if is_high and is_low:
            continue
        if is_high:
            prev = [p for p in out if p.kind in ("HH", "LH")]
            kind = "HH" if not prev or c.high > prev[-1].price else "LH"
            out.append(SwingPoint(i, kind, c.high))
        elif is_low:
            prev = [p for p in out if p.kind in ("HL", "LL")]
            # A lower low than the previous low is LL; a higher low is HL.
            kind = "LL" if not prev or c.low < prev[-1].price else "HL"
            out.append(SwingPoint(i, kind, c.low))
    return out


def market_structure(candles: Sequence[Candle], left: int = 2, right: int = 2) -> List[StructureEvent]:
    """BOS / CHoCH from confirmed swing levels.

    A swing is only actionable once `right` candles have confirmed it, so a
    break is detected on a later candle close beyond the swing price. That
    keeps the detector free of look-ahead: the break candle is the first close
    that could actually have been observed.
    """
    swings = swing_points(candles, left, right)
    breaks: list[tuple[int, str, float]] = []

    for s in swings:
        bullish_level = s.kind in ("HH", "LH")
        for i in range(s.index + right, len(candles)):
            c = candles[i]
            if bullish_level and c.close > s.price:
                breaks.append((i, "bullish", s.price))
                break
            if not bullish_level and c.close < s.price:
                breaks.append((i, "bearish", s.price))
                break

    breaks.sort(key=lambda b: b[0])
    events: List[StructureEvent] = []
    trend: Optional[str] = None
    for index, direction, level in breaks:
        if trend is not None and direction != trend:
            events.append(StructureEvent("CHOCH", direction, index, level))
        else:
            events.append(StructureEvent("BOS", direction, index, level))
        trend = direction
    return events


def fair_value_gaps(candles: Sequence[Candle], min_gap: float = 0.0) -> List[Zone]:
    """3-candle imbalance: gap between candle[i-1] and candle[i+1]."""
    zones: List[Zone] = []
    for i in range(1, len(candles) - 1):
        a, c = candles[i - 1], candles[i + 1]
        if c.low > a.high + min_gap:
            zones.append(Zone("fvg", "bullish", a.high, c.low, i))
        elif c.high < a.low - min_gap:
            zones.append(Zone("fvg", "bearish", c.high, a.low, i))
    return zones


def order_blocks(candles: Sequence[Candle], structure: Sequence[StructureEvent]) -> List[Zone]:
    """Last opposite candle before an impulsive structure break (BOS or CHoCH)."""
    zones: List[Zone] = []
    for ev in structure:
        if ev.kind not in ("BOS", "CHOCH"):
            continue
        for j in range(ev.index - 1, -1, -1):
            c = candles[j]
            if ev.direction == "bullish" and c.close < c.open:
                zones.append(Zone("order_block", "bullish", c.low, c.high, j))
                break
            if ev.direction == "bearish" and c.close > c.open:
                zones.append(Zone("order_block", "bearish", c.low, c.high, j))
                break
    return zones


def liquidity(candles: Sequence[Candle], swings: Sequence[SwingPoint], tolerance: float = 1e-4) -> dict:
    """Equal highs/lows pools and whether price swept them."""
    highs = [s for s in swings if s.kind in ("HH", "LH")]
    lows = [s for s in swings if s.kind in ("HL", "LL")]
    eq_highs = [h for h in highs if any(abs(h.price - o.price) <= tolerance for o in highs if o is not h)]
    eq_lows = [l for l in lows if any(abs(l.price - o.price) <= tolerance for o in lows if o is not l)]
    last = candles[-1] if candles else None
    swept_high = bool(last and eq_highs and last.high > max(h.price for h in eq_highs))
    swept_low = bool(last and eq_lows and last.low < min(l.price for l in eq_lows))
    return {"equal_highs": eq_highs, "equal_lows": eq_lows,
            "swept_high": swept_high, "swept_low": swept_low}


def premium_discount(candles: Sequence[Candle]) -> dict:
    """Equilibrium and premium/discount zones from the visible range."""
    if not candles:
        return {"equilibrium": 0.0, "premium": None, "discount": None}
    high = max(c.high for c in candles)
    low = min(c.low for c in candles)
    eq = (high + low) / 2.0
    return {"equilibrium": eq, "premium": (eq, high), "discount": (low, eq)}


def displacement(candles: Sequence[Candle], lookback: int = 5, mult: float = 1.5) -> List[int]:
    """Indexes of impulsive candles whose body exceeds mult × average body."""
    if len(candles) < lookback + 1:
        return []
    bodies = [abs(c.close - c.open) for c in candles]
    out: List[int] = []
    for i in range(lookback, len(candles)):
        avg = sum(bodies[i - lookback : i]) / lookback
        if avg > 0 and bodies[i] > mult * avg:
            out.append(i)
    return out


def session_of(timestamp: str) -> str:
    """UTC session bucket from an ISO-8601 timestamp.

    London owns 07:00-16:00 UTC, so the London/New York overlap is reported as
    "london" (the session that opened first). New York keeps 16:00-21:00 UTC.
    """
    hour = int(timestamp[11:13])
    if 7 <= hour < 16:
        return "london"
    if 16 <= hour < 21:
        return "newyork"
    if 0 <= hour < 7:
        return "asia"
    return "other"


def analyze(candles: Sequence[Candle], left: int = 2, right: int = 2) -> dict:
    """Full SMC snapshot for one timeframe."""
    swings = swing_points(candles, left, right)
    structure = market_structure(candles, left, right)
    return {
        "swings": swings,
        "structure": structure,
        "order_blocks": order_blocks(candles, structure),
        "fvgs": fair_value_gaps(candles),
        "liquidity": liquidity(candles, swings),
        "premium_discount": premium_discount(candles),
        "displacement": displacement(candles),
        "session": session_of(candles[-1].timestamp) if candles else "other",
    }