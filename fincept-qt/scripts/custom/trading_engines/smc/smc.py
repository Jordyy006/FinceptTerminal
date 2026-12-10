"""Deterministic Smart Money Concepts engine.

Pure functions over lists of normalized candles (see custom/README.md for the
contract). No I/O, no network — every function is unit-testable and
reproducible. This is the reference implementation; the TypeScript and Python
SMC libraries are used only to cross-check detections.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional, Sequence

from smc_lifecycle import unique_order_blocks, zone_lifecycle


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


def parse_timestamp(timestamp: str) -> datetime:
    """ISO-8601 -> aware UTC datetime. MT5 rates are already UTC epochs."""
    text = str(timestamp).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _last_sunday(year: int, month: int) -> datetime:
    day = datetime(year, month + 1, 1) - timedelta(days=1) if month < 12 else datetime(year, 12, 31)
    while day.weekday() != 6:
        day -= timedelta(days=1)
    return day


def _nth_sunday(year: int, month: int, n: int) -> datetime:
    day = datetime(year, month, 1)
    while day.weekday() != 6:
        day += timedelta(days=1)
    return day + timedelta(days=7 * (n - 1))


def london_offset_hours(dt_utc: datetime) -> int:
    """BST (UTC+1) between the last Sundays of March and October, 01:00 UTC."""
    start = _last_sunday(dt_utc.year, 3).replace(hour=1)
    end = _last_sunday(dt_utc.year, 10).replace(hour=1)
    return 1 if start <= dt_utc.replace(tzinfo=None) < end else 0


def newyork_offset_hours(dt_utc: datetime) -> int:
    """EDT (UTC-4) from the 2nd Sunday of March 07:00 UTC to the 1st of November 06:00 UTC."""
    start = _nth_sunday(dt_utc.year, 3, 2).replace(hour=7)
    end = _nth_sunday(dt_utc.year, 11, 1).replace(hour=6)
    return -4 if start <= dt_utc.replace(tzinfo=None) < end else -5


def _local_hour(dt_utc: datetime, offset_hours: int) -> float:
    local = dt_utc + timedelta(hours=offset_hours)
    return local.hour + local.minute / 60.0


# Session windows in local time. Priority mirrors the original engine: the
# London/New York overlap is reported as "london" (the session that opened first).
_TOKYO = (9.0, 18.0)
_LONDON = (8.0, 17.0)
_NEWYORK = (9.5, 17.0)

SESSION_PROFILES = {
    "fx": ("london", "newyork", "asia"),
    "index": ("newyork",),
    "commodity": ("london", "newyork"),
    "synthetic": (),
    "crypto": (),
}


def session_of(timestamp: str, category: str = "fx") -> str:
    """Session bucket at an ISO-8601 timestamp, with DST.

    `category` selects the instrument profile: forex follows London/New York/
    Tokyo, cash indices follow New York, synthetic indices and crypto are
    continuous markets. Timestamps are UTC (MT5 Python API contract); local
    session windows are converted with explicit DST rules.
    """
    try:
        dt = parse_timestamp(timestamp)
    except (ValueError, TypeError):
        return "other"

    profile = SESSION_PROFILES.get((category or "fx").lower(), SESSION_PROFILES["fx"])
    if not profile:
        return "continuous"

    tokyo = _local_hour(dt, 9)
    london = _local_hour(dt, london_offset_hours(dt))
    newyork = _local_hour(dt, newyork_offset_hours(dt))

    if "london" in profile and _LONDON[0] <= london < _LONDON[1]:
        return "london"
    if "newyork" in profile and _NEWYORK[0] <= newyork < _NEWYORK[1]:
        return "newyork"
    if "asia" in profile and _TOKYO[0] <= tokyo < _TOKYO[1]:
        return "asia"
    return "other"


def analyze(candles: Sequence[Candle], left: int = 2, right: int = 2) -> dict:
    """Full SMC snapshot for one timeframe.

    The historical fields are unchanged. `order_blocks_unique` and
    `zone_lifecycle` are additive: no consumer reads them yet, and
    `order_blocks` / `fvgs` keep their legacy behaviour.
    """
    swings = swing_points(candles, left, right)
    structure = market_structure(candles, left, right)
    out = {
        "swings": swings,
        "structure": structure,
        "order_blocks": order_blocks(candles, structure),
        "fvgs": fair_value_gaps(candles),
        "liquidity": liquidity(candles, swings),
        "premium_discount": premium_discount(candles),
        "displacement": displacement(candles),
        "session": session_of(candles[-1].timestamp) if candles else "other",
    }
    blocks = unique_order_blocks(candles, structure)
    out["smc_engine_version"] = "02B-1a"
    out["order_blocks_unique"] = [asdict(block) for block in blocks]
    out["zone_lifecycle"] = [asdict(zone_lifecycle(candles, block)) for block in blocks]
    return out