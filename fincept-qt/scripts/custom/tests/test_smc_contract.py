"""SMC-02A reference contracts. Production source is NOT modified.

Reference tests pin behaviour that is correct today and must not regress.
Spec tests describe the target contract and are reported XFAIL until SMC-02B:
an XPASS after a correction means the spec must be promoted to a reference test.

Run: python scripts/custom/tests/test_smc_contract.py
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SMC = ROOT / "trading_engines" / "smc"
if str(SMC) not in sys.path:
    sys.path.insert(0, str(SMC))

from smc import (  # noqa: E402
    Candle, analyze, fair_value_gaps, liquidity, market_structure, order_blocks,
    swing_points,
)

S1 = [1.0, 1.1, 1.05, 1.15, 1.1, 1.2, 1.15, 1.5]
S2 = S1 + [1.4, 1.45, 1.35, 1.4, 0.9, 0.95]


def series(prices):
    """Deterministic candles: non-zero body, wicks wider than the body.

    The shared `mk` helper sets open = previous close, which makes adjacent
    candles share a wick and cancels the fractals; this builder keeps every
    fractal well defined.
    """
    out = []
    for i, price in enumerate(prices):
        previous = prices[i - 1] if i else price
        direction = 1 if price >= previous else -1
        open_ = price - direction * 0.0002
        out.append(Candle("EURUSD", "M5", f"2026-01-01T{10 + i // 60:02d}:{i % 60:02d}:00Z",
                          open_, max(open_, price) + 0.0005,
                          min(open_, price) - 0.0005, price))
    return out


CONTRACT_VERSION = "smc-02a-v2"


def spec(fn=None, *, strict=True):
    """Mark a target-contract test. Strict specs fail on an unexpected pass."""
    def mark(function):
        function._spec = True
        function._strict = strict
        return function
    return mark(fn) if fn is not None else mark


# ---------------------------------------------------------------------------
# Reference tests - must pass today
# ---------------------------------------------------------------------------


def test_swing_fractal_needs_right_candles():
    candles = series([1.0, 1.3, 1.1, 1.0])
    swings = swing_points(candles, 1, 1)
    assert swings
    assert all(s.index <= len(candles) - 2 for s in swings)


def test_structure_break_uses_close():
    candles = series([1.0, 1.2, 1.1])
    # The wick exceeds the swing high, the close does not.
    candles[-1] = Candle("EURUSD", "M5", "2026-01-01T10:02:00Z", 1.1, 1.35, 1.05, 1.15)
    assert not [e for e in market_structure(candles, 1, 1) if e.level == 1.2005]


def test_order_block_origin_is_deterministic():
    candles = series(S2)
    first = order_blocks(candles, market_structure(candles, 1, 1))
    second = order_blocks(candles, market_structure(candles, 1, 1))
    assert [(z.direction, z.created_index, z.low, z.high) for z in first] == \
        [(z.direction, z.created_index, z.low, z.high) for z in second]


def test_no_lookahead_on_event_prefixes():
    candles = series(S2)
    for event in market_structure(candles, 1, 1):
        prefix = market_structure(candles[:event.index + 1], 1, 1)
        assert any((e.kind, e.direction, e.index, e.level) ==
                   (event.kind, event.direction, event.index, event.level)
                   for e in prefix), event


def test_confirmed_events_are_stable_when_history_grows():
    candles = series(S2)
    full = market_structure(candles, 1, 1)
    prefix = market_structure(candles[:10], 1, 1)
    assert prefix == [e for e in full if e.index < 10]


# ---------------------------------------------------------------------------
# Characterization - documents today's defective behaviour (passes today)
# ---------------------------------------------------------------------------


def test_char_multiple_structure_events_on_one_candle():
    events = market_structure(series(S2), 1, 1)
    per_candle = {}
    for event in events:
        per_candle.setdefault(event.index, []).append(event)
    assert len(per_candle[12]) >= 2, per_candle[12]


def test_char_order_blocks_can_duplicate():
    candles = series(S2)
    zones = order_blocks(candles, market_structure(candles, 1, 1))
    identities = [(z.kind, z.direction, z.low, z.high, z.created_index) for z in zones]
    assert len(identities) > len(set(identities)), identities


def test_char_liquidity_tolerance_is_absolute():
    candles = series([1.0, 1.2, 1.1, 1.5, 1.1, 1.0])
    swings = swing_points(candles, 1, 1)
    assert not liquidity(candles, swings)["equal_highs"]
    # Exactly the same absolute tolerance pools a 0.3 gap at a 1.2 price:
    # the threshold does not depend on the instrument.
    assert liquidity(candles, swings, tolerance=0.31)["equal_highs"]


def test_char_sweep_without_close_confirmation():
    candles = series([1.0, 1.2, 1.1, 1.2, 1.1])
    # Wick above the equal-high pool, close back below it.
    candles.append(Candle("EURUSD", "M5", "2026-01-01T11:00:00Z", 1.25, 1.2505, 1.1795, 1.18))
    swings = swing_points(candles, 1, 1)
    assert liquidity(candles, swings)["swept_high"] is True


def test_char_zones_never_compute_lifecycle():
    candles = series(S2)
    zones = order_blocks(candles, market_structure(candles, 1, 1))
    assert zones
    assert all(not z.mitigated and not z.invalidated for z in zones)
    # Price traded far below the first bullish OB after its creation.
    first = zones[0]
    assert min(c.low for c in candles[first.created_index:]) < first.low


# ---------------------------------------------------------------------------
# Specs - target contract, XFAIL until SMC-02B
# ---------------------------------------------------------------------------


# Non-strict: this synthetic fixture does not discriminate the defect. Keep it
# as a contract reminder; a real annotated case must replace it.
@spec(strict=False)
def test_spec_choch_references_the_protected_swing():
    candles = series(S2)
    events = market_structure(candles, 1, 1)
    choch = next(e for e in events if e.kind == "CHOCH")
    swings = swing_points(candles, 1, 1)
    opposite = [s for s in swings if s.index < choch.index and
                ((choch.direction == "bearish" and s.kind in ("HL", "LL")) or
                 (choch.direction == "bullish" and s.kind in ("HH", "LH")))]
    assert opposite
    assert choch.level == opposite[-1].price


# Non-strict: the real V75 M15 case (2026-12-07T13:45Z) does reproduce it, but
# its candles are not part of this synthetic fixture yet.
@spec(strict=False)
def test_spec_no_bos_alongside_choch_on_one_candle():
    events = market_structure(series(S2), 1, 1)
    groups = {}
    for event in events:
        groups.setdefault((event.index, event.direction), []).append(event.kind)
    assert not any("CHOCH" in kinds and "BOS" in kinds for kinds in groups.values()), groups


# Non-strict: distinct levels on one candle are legitimate (the user's rule),
# so this fixture cannot prove the identity is enforced.
@spec(strict=False)
def test_spec_one_event_per_level_and_candle():
    events = market_structure(series(S2), 1, 1)
    identities = [(e.index, e.direction, round(e.level, 8)) for e in events]
    assert len(identities) == len(set(identities))


@spec
def test_spec_order_blocks_are_unique():
    candles = series(S2)
    zones = order_blocks(candles, market_structure(candles, 1, 1))
    identities = [(z.kind, z.direction, z.low, z.high, z.created_index) for z in zones]
    assert len(identities) == len(set(identities))


@spec
def test_spec_order_block_invalidated_after_traversal():
    candles = series(S2)
    zones = order_blocks(candles, market_structure(candles, 1, 1))
    bullish = next(z for z in zones if z.direction == "bullish")
    assert any(c.close < bullish.low for c in candles[bullish.created_index:])
    assert bullish.invalidated


@spec
def test_spec_fvg_lifecycle():
    candles = series([1.0, 1.05, 1.2, 1.1, 1.0, 0.9])
    gaps = fair_value_gaps(candles)
    assert gaps
    assert gaps[0].invalidated or gaps[0].mitigated


@spec
def test_spec_sweep_requires_close_beyond_pool():
    candles = series([1.0, 1.2, 1.1, 1.2, 1.1])
    candles.append(Candle("EURUSD", "M5", "2026-01-01T11:00:00Z", 1.25, 1.2505, 1.1795, 1.18))
    swings = swing_points(candles, 1, 1)
    assert liquidity(candles, swings)["swept_high"] is False


@spec
def test_spec_liquidity_tolerance_is_instrument_aware():
    parameters = inspect.signature(liquidity).parameters
    assert {"tick_size", "atr", "tolerance_scale"} & set(parameters)


@spec
def test_spec_persistent_identity_has_timestamps():
    candles = series(S2)
    event = market_structure(candles, 1, 1)[0]
    zone = order_blocks(candles, market_structure(candles, 1, 1))[0]
    assert getattr(event, "timestamp_utc", None)
    assert getattr(zone, "created_at_utc", None)


@spec
def test_spec_engine_is_versioned():
    assert analyze(series(S2)).get("engine_version")


@spec
def test_spec_liquidity_pools_are_grouped_once():
    candles = series([1.0, 1.2, 1.1, 1.2, 1.1])
    swings = swing_points(candles, 1, 1)
    pools = liquidity(candles, swings)["equal_highs"]
    assert len(pools) == 1  # one pool, not one entry per matching swing
    assert pools[0].price == 1.2005  # median of the group


@spec
def test_spec_zone_mitigated_by_wick_then_invalidated_by_close():
    candles = series([1.0, 1.05, 1.2])
    gap = fair_value_gaps(candles)[0]
    midpoint = (gap.low + gap.high) / 2
    # Wick reaches the midpoint, close stays inside the zone.
    candles.append(Candle("EURUSD", "M5", "2026-01-01T10:03:00Z",
                          gap.high - 0.01, gap.high, midpoint - 0.0001, gap.high - 0.02))
    touched = fair_value_gaps(candles)[0]
    assert touched.mitigated and not touched.invalidated
    # A close beyond the far edge invalidates it.
    candles.append(Candle("EURUSD", "M5", "2026-01-01T10:04:00Z",
                          gap.low + 0.01, gap.low + 0.02, gap.low - 0.05, gap.low - 0.01))
    invalidated = fair_value_gaps(candles)[0]
    assert invalidated.invalidated


@spec
def test_spec_sweep_has_a_penetration_threshold():
    parameters = inspect.signature(liquidity).parameters
    assert {"min_ticks", "min_atr_frac"} & set(parameters)


# ---------------------------------------------------------------------------
# Harness: XFAIL for specs, FAIL for references
# ---------------------------------------------------------------------------


def run(namespace) -> int:
    print(f"contract {CONTRACT_VERSION}")
    failures = 0
    for name, fn in list(namespace.items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        is_spec = getattr(fn, "_spec", False)
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - contract harness
            if is_spec:
                print(f"xfail {name}: {type(exc).__name__}: {exc}")
            else:
                failures += 1
                print(f"FAIL  {name}: {type(exc).__name__}: {exc}")
            continue
        if not is_spec:
            print(f"ok    {name}")
        elif getattr(fn, "_strict", True):
            failures += 1
            print(f"XPASS {name}: unexpected pass - promote it to a reference test")
        else:
            print(f"xpass {name}: non-strict, the fixture does not discriminate")
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(run(globals()))
