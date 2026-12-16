#!/usr/bin/env python3
"""PRE-FNCPT-002 calibration collection driver (G2 live run).

Authorization: decider said "Fais tout ce qui reste pour atteindre
l'objectif" on 2026-12-16 (recorded in session). Frozen protocol:
PRE-FNCPT-002_FROZEN.md section 2/7/8 - historical calibration window
2025-06-12T00:00:00Z -> 2025-12-12T00:00:00Z, strictly read-only
(copy_rates_range only via mt5_collector_adapter.Mt5Source; the adapter
exposes no order/position surface and none is called here). D-6 intact.

Fail-closed: if MetaTrader5 does not initialize or the terminal is not
connected, exits 2 WITHOUT writing anything.

Instruments: the depth-proven set from the frozen doc section 7
(EURUSD, GBPUSD, XAUUSD, Volatility 75). The V75 broker symbol name is
resolved from the live catalog (contains "Volatility 75" or equals a
V75-style name); if absent it is skipped and reported, never guessed.
Timeframes: M15 trigger + H1/H4 confirmation (frozen section 4).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
sys.path.insert(0, str(HERE.parent))

import collector  # noqa: E402
from mt5_collector_adapter import Mt5Source  # noqa: E402

START = datetime(2025, 6, 12, tzinfo=timezone.utc)
END = datetime(2025, 12, 12, tzinfo=timezone.utc)
TIMEFRAMES = ["M15", "H1", "H4"]
OUT_DIR = (REPO.parents[0] / "SMC-LONG-HISTORY" / "PRE-FNCPT-002-calibration")
COLLECTION_ID = "pre-fncpt-002-calibration-001"


def resolve_catalog(mt5):
    names = {s.name for s in (mt5.symbols_get() or [])}
    wanted = [("EURUSD", "fx_major"), ("GBPUSD", "fx_major"), ("XAUUSD", "metal")]
    catalog = {}
    skipped = []
    for symbol, category in wanted:
        if symbol not in names:
            skipped.append(symbol)
            continue
        info = mt5.symbol_info(symbol)
        catalog[symbol] = {
            "timeframes": TIMEFRAMES,
            "category": category,
            "point": float(info.point) if info else None,
        }
    v75 = sorted(n for n in names
                 if "volatility 75" in n.lower() or n.upper() == "V75"
                 or n.upper().startswith("V75"))
    if v75:
        name = v75[0]
        info = mt5.symbol_info(name)
        catalog[name] = {
            "timeframes": TIMEFRAMES,
            "category": "synthetic",
            "point": float(info.point) if info else None,
        }
    else:
        skipped.append("Volatility75(unresolved)")
    return catalog, skipped


def main() -> int:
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
        catalog, skipped = resolve_catalog(mt5)
        if not catalog:
            print(json.dumps({"status": "REFUSED", "reason": "empty catalog",
                              "skipped": skipped}))
            return 2
        manifest = collector.collect(Mt5Source(mt5), catalog, START, END,
                                     OUT_DIR, COLLECTION_ID)
        print(json.dumps({
            "status": "COLLECTED",
            "out_dir": str(OUT_DIR),
            "symbols": sorted(catalog),
            "skipped": skipped,
            "manifest_sha256": manifest.get("manifest_sha256") or manifest.get("sha256"),
            "files": manifest.get("files"),
        }, default=str))
        return 0
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
