"""SMC-02B-1a reference tests: additive lifecycle, legacy behaviour unchanged.

The 12 tests of test_smc.py are not modified.
"""

import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "trading_engines" / "smc") not in sys.path:
    sys.path.insert(0, str(ROOT / "trading_engines" / "smc"))

from _harness import run  # noqa: E402

from smc import Candle, analyze, market_structure, order_blocks  # noqa: E402

# Self-contained fixtures: this file must run in a clean checkout without
# test_smc_contract.py (which is not committed).
S1 = [1.0, 1.1, 1.05, 1.15, 1.1, 1.2, 1.15, 1.5]
S2 = S1 + [1.4, 1.45, 1.35, 1.4, 0.9, 0.95]


def series(prices):
    out = []
    for i, price in enumerate(prices):
        previous = prices[i - 1] if i else price
        direction = 1 if price >= previous else -1
        open_ = price - direction * 0.0002
        out.append(Candle("EURUSD", "M5", f"2026-01-01T{10 + i // 60:02d}:{i % 60:02d}:00Z",
                          open_, max(open_, price) + 0.0005,
                          min(open_, price) - 0.0005, price))
    return out
from smc_lifecycle import (  # noqa: E402
    UniqueOrderBlock, unique_order_blocks, visible_at, zone_lifecycle,
)

NEW_KEYS = ("smc_engine_version", "order_blocks_unique", "zone_lifecycle")
# Hash of analyze(series(LONG)) BEFORE the additive change (origin/main engine):
# json.dumps(snapshot, sort_keys=True, default=str), SHA-256.
LEGACY_SHA256 = "8f525b821512e13245ca21a46f487a7d7e91d83580f76ecaedc21cee04e32a5b"
LONG = [100 + 10 * math.sin(i / 5) + (i % 7) for i in range(200)]


def candle(i, open_, high, low, close):
    return Candle("X", "M15", f"2026-01-01T10:{i:02d}:00Z", open_, high, low, close)


def bull_block(known_at=0, low=100.0, high=110.0, origin=0):
    return UniqueOrderBlock("bullish", origin, low, high, known_at, (known_at,))


# ---------------------------------------------------------------------------
# Neutrality and additive shape
# ---------------------------------------------------------------------------


def test_legacy_fields_are_unchanged():
    snapshot = analyze(series(LONG))
    for key in NEW_KEYS:
        snapshot.pop(key)
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True, default=str).encode()).hexdigest()
    assert digest == LEGACY_SHA256, digest


def test_new_fields_are_additive():
    snapshot = analyze(series(LONG))
    assert snapshot["smc_engine_version"] == "02B-1a"
    assert snapshot["order_blocks_unique"] and snapshot["zone_lifecycle"]
    assert len(snapshot["order_blocks_unique"]) == len(snapshot["zone_lifecycle"])
    assert len(snapshot["order_blocks_unique"]) <= len(snapshot["order_blocks"])
    # Legacy lists are still there, untouched.
    assert isinstance(snapshot["order_blocks"], list)
    assert isinstance(snapshot["fvgs"], list)


def test_deduplication_on_s2():
    candles = series(S2)
    structure = market_structure(candles, 1, 1)
    legacy = order_blocks(candles, structure)
    unique = unique_order_blocks(candles, structure)
    assert len(legacy) == 8, len(legacy)
    assert len(unique) == 5, len(unique)


# ---------------------------------------------------------------------------
# Causality
# ---------------------------------------------------------------------------


def test_prefix_transitions():
    candles = series(LONG)
    blocks = unique_order_blocks(candles, market_structure(candles))
    assert blocks
    for block in blocks:
        full = zone_lifecycle(candles, block).transitions
        for asof in range(block.known_at, len(candles)):
            prefix = zone_lifecycle(candles, block, asof=asof).transitions
            expected = tuple(step for step in full if step[0] <= asof)
            assert prefix == expected, (block.origin_index, asof, prefix, expected)


def test_future_candles_cannot_change_asof():
    candles = series(LONG)
    block = unique_order_blocks(candles, market_structure(candles))[0]
    asof = min(len(candles) - 1, block.known_at + 5)
    expected = zone_lifecycle(candles, block, asof=asof)
    noisy = list(candles[:asof + 1]) + [candle(i, 1, 2, 0.5, 1) for i in range(20)]
    assert zone_lifecycle(noisy, block, asof=asof) == expected


def test_blocks_discovered_on_a_prefix_are_a_subset():
    candles = series(LONG)
    full = unique_order_blocks(candles, market_structure(candles))
    asof = 120
    prefix = unique_order_blocks(candles[:asof], market_structure(candles[:asof]))
    known_full = {(b.direction, b.origin_index, b.low, b.high) for b in full
                  if b.known_at <= asof}
    known_prefix = {(b.direction, b.origin_index, b.low, b.high) for b in prefix}
    assert known_prefix <= known_full, known_prefix - known_full


def test_visibility_starts_at_known_at():
    block = bull_block(known_at=3)
    assert not visible_at(block, 2)
    assert visible_at(block, 3)
    candles = [candle(i, 105, 111, 99, 105) for i in range(5)]
    assert zone_lifecycle(candles, block, asof=2).transitions == ()


# ---------------------------------------------------------------------------
# Lifecycle rules
# ---------------------------------------------------------------------------


def test_wick_only_is_touched_not_invalidated():
    block = bull_block(known_at=0)
    candles = [candle(0, 105, 111, 99, 105), candle(1, 108, 109, 101, 108)]
    life = zone_lifecycle(candles, block, asof=1)
    assert life.state == "touched"
    assert life.transitions == ((1, "touched"),)


def test_traversal_records_touched_then_invalidated():
    block = bull_block(known_at=0)
    candles = [candle(0, 105, 111, 99, 105), candle(1, 106, 107, 95, 96)]
    life = zone_lifecycle(candles, block, asof=1)
    assert life.transitions == ((1, "touched"), (1, "invalidated"))
    assert life.state == "invalidated"


def test_gap_below_zone_invalidates_without_touch():
    block = bull_block(known_at=0)
    candles = [candle(0, 105, 111, 99, 105), candle(1, 95, 96, 90, 91)]
    life = zone_lifecycle(candles, block, asof=1)
    assert life.transitions == ((1, "invalidated"),)
    assert life.state == "invalidated"


def test_determinism():
    candles = series(LONG)
    first = [zone_lifecycle(candles, b) for b in unique_order_blocks(candles, market_structure(candles))]
    second = [zone_lifecycle(candles, b) for b in unique_order_blocks(candles, market_structure(candles))]
    assert first == second


if __name__ == "__main__":
    sys.exit(run(globals()))
