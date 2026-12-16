#!/usr/bin/env python3
"""Calibration signal frequency for PRE-FNCPT-001 (read-only).

Counts entries of the frozen rule on the CALIBRATION slice only, per the
protocol: this is the only data read allowed before the freeze. It reports no
PnL, no win rate and no expectancy.

Rule: CHoCH confirmed by market_structure(), then the most recent unique OB of
the same direction, known (known_at <= event index) and not invalidated at the
event, entry at the close of the first M15 candle whose range overlaps the zone
within 20 bars, one position at a time, 20-bar hold.
"""

from __future__ import annotations

import json
import statistics
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from path_guard import refuse_frozen

from smc import Candle, analyze
from smc_lifecycle import unique_order_blocks, zone_lifecycle

def _snapshot_dir() -> Path:
    env = os.environ.get("FINCEPT_SNAPSHOT_DIR")
    if not env:
        raise SystemExit(
            "FINCEPT_SNAPSHOT_DIR is required (path to the exported candles snapshot)")
    return Path(env)


BASE = None  # resolved lazily in main() via _snapshot_dir()
CAL_START = datetime(2025, 12, 12, 14, 30, tzinfo=timezone.utc)
CAL_END = datetime(2026, 6, 13, 0, 7, 30, tzinfo=timezone.utc)
HOLD = 20
WAIT = 20


def parse(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def load(path: Path) -> list[Candle]:
    candles = []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        s, tf, ts, o, h, l, c, vol, *_ = line.split(",")
        candles.append(Candle(s, tf, ts, float(o), float(h), float(l), float(c),
                              volume=float(vol)))
    return candles


def atr(candles: list[Candle], index: int, period: int = 14) -> float:
    trs = []
    for i in range(max(1, index - period + 1), index + 1):
        c, p = candles[i], candles[i - 1]
        trs.append(max(c.high - c.low, abs(c.high - p.close), abs(c.low - p.close)))
    return sum(trs) / len(trs) if trs else 0.0


def state_at(lifecycle, index: int) -> str:
    state = "active"
    for at, step in lifecycle.transitions:
        if at > index:
            break
        state = step
    return state


def count_entries(candles: list[Candle]) -> dict:
    snapshot = analyze(candles)
    start = next(i for i, c in enumerate(candles) if parse(c.timestamp) >= CAL_START)
    end = next((i for i, c in enumerate(candles) if parse(c.timestamp) > CAL_END), len(candles) - 1)
    blocks = unique_order_blocks(candles, snapshot["structure"])
    lifecycles = {b.origin_index: zone_lifecycle(candles, b) for b in blocks}
    entries = 0
    embargo_excluded = 0
    blocked_until = -1
    for event in snapshot["structure"]:
        if event.index < start or event.index > end or event.kind != "CHOCH":
            continue
        if event.index <= blocked_until:
            continue
        candidates = [b for b in blocks
                      if b.direction == event.direction and b.known_at <= event.index
                      and state_at(lifecycles[b.origin_index], event.index) != "invalidated"]
        if not candidates:
            continue
        zone = max(candidates, key=lambda b: b.origin_index)
        for j in range(event.index + 1, min(event.index + WAIT + 1, len(candles))):
            if state_at(lifecycles[zone.origin_index], j) == "invalidated":
                break
            if candles[j].low <= zone.high and candles[j].high >= zone.low:
                if j + HOLD > end:
                    embargo_excluded += 1
                entries += 1
                blocked_until = j + HOLD
                break
    return {"bars": len(candles), "entries_calibration": entries,
            "entries_embargo_excluded": embargo_excluded}


def main() -> int:
    BASE = _snapshot_dir()
    manifest = json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))
    results, errors = {}, {}
    for name in manifest["files"]:
        if not name.endswith("_M15.csv"):
            continue
        symbol = name.split("/")[-1].replace("_M15.csv", "")
        if symbol == "USDCHF":  # excluded: one day of history
            continue
        try:
            candles = load(BASE / name)
            results[symbol] = count_entries(candles)
        except Exception as exc:  # isolate one instrument
            errors[symbol] = f"{type(exc).__name__}: {exc}"
    total = sum(r["entries_calibration"] for r in results.values())
    # Golden gate: the harness must reproduce the frozen calibration count exactly,
    # otherwise it is the harness or the parameters that are wrong -> stop.
    golden_path = BASE.parent / "PRE-FNCPT-001_CALIBRATION_FREQUENCY.json"
    if golden_path.exists():
        golden = json.loads(golden_path.read_text(encoding="utf-8"))["total_entries_calibration"]
        if total != golden:
            print(json.dumps({"status": "GOLDEN_MISMATCH", "golden": golden, "computed": total}))
            return 2
        print(f"golden reproduced exactly: {total}")

    embargo_total = sum(row.get("entries_embargo_excluded", 0) for row in results.values())
    out = {"entries_embargo_excluded": embargo_total,
           "entries_with_embargo": total - embargo_total,
           "calibration_start_utc": CAL_START.isoformat(), "calibration_end_utc": CAL_END.isoformat(),
           "rule": "CHoCH + most recent known non-invalidated OB, entry on overlap within 20 bars, "
                   "20-bar hold, one position at a time",
           "instruments": results, "errors": errors,
           "total_entries_calibration": total,
           "expected_entries_validation_same_duration": total,
           "meets_100_trades_per_pooled_test": total >= 100}
    out_env = os.environ.get("FINCEPT_CALIBRATION_OUT")
    path = refuse_frozen(out_env or Path(__file__).resolve().parents[4] / "calibration_pin_output.json")
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"total_entries_calibration": total,
                      "instruments": len(results), "errors": len(errors),
                      "meets_100": total >= 100,
                      "top": sorted(((r["entries_calibration"], s) for s, r in results.items()),
                                    reverse=True)[:8]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())


