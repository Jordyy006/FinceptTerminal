#!/usr/bin/env python3
"""Zone identity (D-5): strict selection keys on (direction, origin_index).

Two zones sharing origin_index with opposite directions must keep their
own lifecycle state; a strict zone with no lifecycle row must raise.
"""

import sys
from pathlib import Path

CUSTOM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CUSTOM / "trading_engines" / "smc"))

from zone_select import select_obs  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


def snap_with(lifecycle_rows, unique=True):
    snap = {
        "order_blocks": [
            {"direction": "bullish", "created_index": 10, "low": 90.0, "high": 100.0},
            {"direction": "bearish", "created_index": 10, "low": 200.0, "high": 210.0},
        ],
        "zone_lifecycle": lifecycle_rows,
    }
    if unique:
        snap["order_blocks_unique"] = [
            {"direction": "bullish", "origin_index": 10, "low": 90.0, "high": 100.0},
            {"direction": "bearish", "origin_index": 10, "low": 200.0, "high": 210.0},
            {"direction": "bullish", "origin_index": 20, "low": 300.0, "high": 310.0},
        ]
    return snap


rows = [
    {"block": {"direction": "bullish", "origin_index": 10}, "state": "invalidated"},
    {"block": {"direction": "bearish", "origin_index": 10}, "state": "touched"},
    {"block": {"direction": "bullish", "origin_index": 20}, "state": "active"},
]
kept = select_obs(snap_with(rows), 30, "strict")
keys = [(b["direction"], b["origin_index"]) for b in kept]
check("collision: each direction keeps its own state",
      keys == [("bearish", 10), ("bullish", 20)])

try:
    select_obs(snap_with(rows[:1] + rows[2:]), 30, "strict")
    check("unmatched strict zone raises", False)
except ValueError:
    check("unmatched strict zone raises", True)

legacy = select_obs(snap_with(rows), 30, "legacy")
check("legacy mode unchanged (both zones)",
      [b["direction"] for b in legacy] == ["bullish", "bearish"])

snap0 = {
    "order_blocks": [],
    "order_blocks_unique": [
        {"direction": "bullish", "origin_index": 0, "low": 1.0, "high": 2.0},
    ],
    "zone_lifecycle": [
        {"block": {"direction": "bullish", "origin_index": 0}, "state": "active"},
    ],
}
kept0 = select_obs(snap0, 5, "strict", recent_bars=5)
check("origin_index 0 kept at recency boundary (floor 0)",
      [(b["direction"], b["origin_index"]) for b in kept0] == [("bullish", 0)])

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
