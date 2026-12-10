#!/usr/bin/env python3
"""Read-only SMC baseline for SMC-02B-1 (Plan 0).

Loads the exported M15 candles, runs the current smc.analyze() with its
default parameters, writes a deterministic JSON snapshot and prints its
SHA-256. It never modifies the engine.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict, fields, is_dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "trading_engines" / "smc") not in sys.path:
    sys.path.insert(0, str(ROOT / "trading_engines" / "smc"))

from smc import Candle, analyze  # noqa: E402


def read_candles(path: Path) -> list[Candle]:
    candles = []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        if not line.strip():
            continue
        # symbol,timeframe,timestamp_open_utc,open,high,low,close,tick_volume,spread,real_volume
        symbol, timeframe, timestamp, open_, high, low, close, volume, _spread, _real = \
            line.split(",")
        candles.append(Candle(symbol=symbol, timeframe=timeframe, timestamp=timestamp,
                              open=float(open_), high=float(high), low=float(low),
                              close=float(close), volume=float(volume),
                              source="MT5", is_closed=True))
    return candles


def jsonable(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    raw = args.csv.read_bytes()
    candles = read_candles(args.csv)
    snapshot = analyze(candles)
    baseline = {
        "meta": {
            "csv": args.csv.name,
            "csv_sha256": hashlib.sha256(raw).hexdigest(),
            "rows": len(candles),
            "candle_definition": {
                "fields": [field.name for field in fields(Candle)],
                "note": "timestamp is the MT5 bar open time in UTC; spread and real_volume "
                        "are not part of Candle",
            },
            "engine_call": "smc.analyze(candles)",
            "params": {"left": 2, "right": 2},
            "note": "analyze() returns no MTF verdict (it needs five timeframes); only the "
                    "single-timeframe snapshot is recorded.",
        },
        "snapshot": jsonable(snapshot),
    }
    text = json.dumps(baseline, indent=2, sort_keys=True, default=str)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text + "\n", encoding="utf-8")

    print("baseline_sha256", hashlib.sha256((text + "\n").encode("utf-8")).hexdigest())
    print("zones", len(snapshot["order_blocks"]), "fvgs", len(snapshot["fvgs"]),
          "events", len(snapshot["structure"]), "swings", len(snapshot["swings"]),
          "equal_highs", len(snapshot["liquidity"]["equal_highs"]),
          "equal_lows", len(snapshot["liquidity"]["equal_lows"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
