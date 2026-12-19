#!/usr/bin/env python3
"""PRE-FNCPT-002 validation forward collection (locked candidate S-H3).

Collects virgin forward data AFTER the candidate lock
(candidate_lock_v1.json, 2026-12-16) for the locked perimeter:
Volatility 75 (1s) Index, M15/H1/H4, window start 2026-12-17T00:00:00Z
(day after lock; the frozen 24h embargo precedes any validation READ,
collection itself is forward-only from the freeze per FROZEN §2).

Read-only (copy_rates_range via Mt5Source; no order surface). Fail-closed
when MT5 is not connected: exits 2 without writing. Each run rebuilds
the full [start, now) window deterministically into the output dir, so
periodic re-runs are idempotent snapshots of the same virgin tranche.

Usage: python validation_collect.py [--symbols "A,B"] [--start ISO]
       [--end ISO] [--out NAME]
Defaults target the locked synthetics perimeter only. Expanding the
symbol set is an exploratory act and must not be mixed into this
confirmatory tranche directory.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))

import collector  # noqa: E402
from mt5_collector_adapter import Mt5Source  # noqa: E402

DEFAULT_START = "2026-12-17T00:00:00Z"
DEFAULT_SYMBOLS = ["Volatility 75 (1s) Index"]
TIMEFRAMES = ["M15", "H1", "H4"]


def collection_root() -> Path:
    for parent in HERE.parents:
        if (parent / "SMC-LONG-HISTORY").is_dir():
            return parent / "SMC-LONG-HISTORY"
    return HERE.parents[5] / "SMC-LONG-HISTORY"


def parse_iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    p.add_argument("--start", default=DEFAULT_START)
    p.add_argument("--end", default=None, help="ISO end (default: now)")
    p.add_argument("--out", default="PRE-FNCPT-002-validation-S")
    p.add_argument("--timeframes", default=",".join(TIMEFRAMES),
                   help="comma list, e.g. M5 for the frozen Drift protocol")
    a = p.parse_args(argv)
    start = parse_iso(a.start)
    end = parse_iso(a.end) if a.end else datetime.now(timezone.utc)
    if end <= start:
        print(json.dumps({"status": "REFUSED",
                          "reason": f"empty window [{a.start}, {a.end or 'now'}): no virgin data yet"}))
        return 2
    symbols = [s.strip() for s in a.symbols.split(",") if s.strip()]
    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        print(json.dumps({"status": "REFUSED", "reason": f"MetaTrader5 unavailable: {exc}"}))
        return 2
    if not mt5.initialize():
        print(json.dumps({"status": "REFUSED",
                          "reason": f"initialize failed: {mt5.last_error()}"}))
        return 2
    try:
        term = mt5.terminal_info()
        if not term or not term.connected:
            print(json.dumps({"status": "REFUSED",
                              "reason": "terminal not connected (locked or logged out)"}))
            return 2
        catalog = {}
        for symbol in symbols:
            info = mt5.symbol_info(symbol)
            if info is None:
                print(json.dumps({"status": "REFUSED",
                                  "reason": f"unknown symbol {symbol}"}))
                return 2
            catalog[symbol] = {
                "timeframes": [t.strip() for t in a.timeframes.split(",") if t.strip()],
                "category": "synthetic",
                "point": float(info.point)}
        out_dir = collection_root() / a.out
        manifest = collector.collect(
            Mt5Source(mt5), catalog, start, end, out_dir,
            f"pre-fncpt-002-validation-S-{start:%Y%m%d}")
        print(json.dumps({
            "status": "COLLECTED", "out_dir": str(out_dir),
            "symbols": symbols, "start": a.start,
            "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "files": manifest.get("files"),
        }, default=str))
        return 0
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
