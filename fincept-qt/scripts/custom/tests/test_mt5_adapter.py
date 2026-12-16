#!/usr/bin/env python3
"""G2 adapter tests on an in-memory fake MT5 (no terminal, no network)."""

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / "scripts/custom/tools"))
import collector  # noqa: E402
import mt5_collector_adapter as adapter  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


class FakeMt5:
    TIMEFRAME_M15 = 15

    def __init__(self):
        self.calls = []
        base = datetime(2025, 6, 12, tzinfo=timezone.utc)
        self._bars = []
        for i in range(8):
            ts = base + timedelta(minutes=15 * i)
            self._bars.append({
                "time": int(ts.timestamp()), "open": 1.1, "high": 1.101,
                "low": 1.099, "close": 1.1005, "tick_volume": 100 + i,
                "spread": 15, "real_volume": 0,
            })

    def copy_rates_range(self, symbol, timeframe, start, end):
        self.calls.append((symbol, timeframe, start, end))
        lo, hi = int(start.timestamp()), int(end.timestamp())
        return [b for b in self._bars if lo <= b["time"] < hi]

    def last_error(self):
        return (0, "ok")


fake = FakeMt5()
src = adapter.Mt5Source(fake)
start = datetime(2025, 6, 12, tzinfo=timezone.utc)
end = start + timedelta(hours=2)
cat = {"EURUSD": {"timeframes": ["M15"], "category": "fx_major", "point": 1e-05}}
with tempfile.TemporaryDirectory(prefix="adapter_test_") as td:
    manifest = collector.collect(src, cat, start, end, Path(td) / "out")
    rows = manifest["per_symbol"]["EURUSD"]["M15"]
    check("adapter rows collected", rows["rows"] == 8)
    check("range passed to MT5 verbatim",
          fake.calls and fake.calls[0][2] == start and fake.calls[0][3] == end)
    csv_text = (Path(td) / "out" / "EURUSD_M15.csv").read_text(encoding="utf-8")
    check("spread_points preserved", ",15," in csv_text)
    check("real_volume zero preserved", ",0,true" in csv_text)

src_text = (HERE.parents[3] / "scripts/custom/tools/mt5_collector_adapter.py").read_text(encoding="utf-8")
for forbidden in ("order_send", "order_check", "order_modify", "positions_get"):
    check(f"adapter source has no {forbidden} call",
          f"{forbidden}(" not in src_text)

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
