#!/usr/bin/env python3
"""FQI-002-04A acceptance: collector on deterministic fixtures only.

No MT5, no network, no real data. Writes only under its temp output dir.
"""

import hashlib
import importlib.util
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "scripts/custom/tools"))
import collector  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


def row(symbol, tf, ts, o=100.0, spread=2, closed=True, real=None, tick=10):
    r = {"symbol": symbol, "timeframe": tf, "timestamp_utc": ts,
         "open": o, "high": o + 1, "low": o - 1, "close": o + 0.5,
         "tick_volume": tick, "spread_points": spread, "is_closed": closed}
    if real is not None:
        r["real_volume"] = real
    return r


START = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
END = datetime(2026, 1, 6, 0, 0, tzinfo=timezone.utc)

CAT = {
    "EURUSD": {"timeframes": ["M15"], "category": "fx_major", "point": 0.00001},
    "XAUUSD": {"timeframes": ["M15"], "category": "metal", "point": 0.01},
}

rows = []
base = START
for i in range(96):
    ts = (base + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows.append(row("EURUSD", "M15", ts))
rows.append(row("EURUSD", "M15", rows[0]["timestamp_utc"]))            # duplicate
rows.append(row("EURUSD", "M15", "2026-01-04T23:45:00Z"))              # before range
rows.append(row("EURUSD", "M15", "2026-01-06T00:00:00Z"))              # at end (excluded)
partial = row("EURUSD", "M15", "2026-01-05T23:50:00Z")
rows.append(partial)                                                    # partial (<end)
rows.append(row("EURUSD", "M15", "2026-01-05T04:07:00Z", closed=False))  # open candle (off-grid)
rows.append(row("EURUSD", "M15", "2026-01-05T05:07:00Z", spread=None))  # spread absent (off-grid)
bad = row("EURUSD", "M15", "2026-01-05T06:07:00Z")
bad["close"] = bad["high"] + 5                                      # close above high
rows.append(bad)
bad2 = row("EURUSD", "M15", "2026-01-05T07:07:00Z")
bad2["open"] = None
rows.append(bad2)                                                       # non-numeric OHLC
rows.append(row("ZZZ", "M15", "2026-01-05T00:00:00Z"))                  # uncatalogued
xau = row("XAUUSD", "M15", "2026-01-05T00:00:00Z", real=0)              # real_volume zero kept
rows.append(xau)

with tempfile.TemporaryDirectory(prefix="collector_test_") as td:
    out1, out2 = Path(td) / "one", Path(td) / "two"
    m1 = collector.collect(collector.FixtureSource(rows), CAT, START, END, out1)
    m2 = collector.collect(collector.FixtureSource(rows), CAT, START, END, out2)

    eurusd = (out1 / "EURUSD_M15.csv").read_text(encoding="utf-8").splitlines()
    check("CSV header exact", eurusd[0] == ",".join(collector.CSV_COLUMNS))
    check("no row before range", all("2026-01-05T00:00" <= ln.split(",")[2] for ln in eurusd[1:]))
    check("no row at/after end", all(ln.split(",")[2] < "2026-01-06T00:00" for ln in eurusd[1:]))
    check("duplicates reported once", len(m1["quality"]["duplicates"]) == 1)
    check("uncatalogued excluded explicitly",
          any(e["symbol"] == "ZZZ" for e in m1["quality"]["excluded_uncatalogued"]))
    check("invalid timestamp reported", m1["quality"]["invalid_rows"] >= 2)
    check("inconsistent OHLC reported",
          any("inconsistent" in e for e in m1["quality"]["errors"]))
    check("missing spread reported, not invented",
          any("spread" in e for e in m1["quality"]["errors"]))
    check("open candle excluded from signal view",
          m1["per_symbol"]["EURUSD"]["M15"]["signal_eligible"]
          == m1["per_symbol"]["EURUSD"]["M15"]["rows"] - 1)
    xau_csv = (out1 / "XAUUSD_M15.csv").read_text(encoding="utf-8")
    check("real_volume zero preserved (not tick_volume)",
          ",0,true" in xau_csv)
    check("catalog hash stable", m1["catalog_sha256"] == collector.catalog_hash(CAT))
    check("deterministic artifacts",
          m1["artifacts_sha256"] == m2["artifacts_sha256"])
    for name, sha in m1["artifacts_sha256"].items():
        check(f"artifact hash ok {name}",
              hashlib.sha256((out1 / name).read_bytes()).hexdigest() == sha)
    check("manifest has required keys",
          all(k in m1 for k in ("collection_id", "start_utc", "end_utc",
                                "catalog_sha256", "symbols", "per_symbol",
                                "quality", "artifacts_sha256")))
    check("no order/network markers in collector source",
          "order_send" not in (REPO / "scripts/custom/tools/collector.py").read_text(encoding="utf-8")
          and "MetaTrader5" not in (REPO / "scripts/custom/tools/collector.py").read_text(encoding="utf-8"))

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
