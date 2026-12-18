#!/usr/bin/env python3
"""FQI-002 experimental detectors: hand-built cases + prefix invariance.

No I/O beyond stdout. HTF bias is stubbed (duck-typed .at) so each
detector's own logic is exercised in isolation; bias wiring is covered
by the mtf engine tests.
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "scripts/custom/trading_engines/smc"))

from smc import Candle  # noqa: E402
import smc_experimental as x  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


class StubBias:
    def __init__(self, value):
        self.value = value

    def at(self, ts):
        return self.value


T0 = datetime(2026, 1, 5, tzinfo=timezone.utc)


def series(rows, symbol="EURUSD"):
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        ts = (T0 + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(Candle(symbol, "M15", ts, float(o), float(h), float(l), float(c)))
    return out


def flat(n, base=100.0):
    return [(base, base + 0.15, base - 0.15, base + 0.1)] * n


# --- H3: bullish FVG then first mitigation touch -------------------------
rows = flat(30)
rows += [(100.0, 101.0, 99.5, 100.5),     # a (gap origin)
         (100.5, 101.2, 100.4, 101.0),   # b -> FVG created here [101.0, 101.4]
         (101.5, 103.0, 101.4, 102.5)]   # c (gap completion)
fvg_created = len(rows) - 2
rows += [(102.5, 103.0, 102.2, 102.8)] * 3   # away
rows.append((101.8, 102.0, 100.9, 101.2))    # touch: range hits zone, close >= low
touch_idx = len(rows) - 1
sigs = x.detect_h3(series(rows), StubBias("bullish"), StubBias("bullish"))
hit = [s for s in sigs if s.object_id == f"fvg@{fvg_created}:bullish"]
check("H3 bullish FVG signal at first touch", len(hit) == 1 and hit[0].signal_index == touch_idx)
check("H3 stop below zone low", bool(hit) and hit[0].stop_level < 101.0)
check("H3 bias filter blocks misaligned", not x.detect_h3(
    series(rows), StubBias("bearish"), StubBias("bullish")))


# --- H1: bearish trend then bullish CHoCH with recent OB ------------------
rows = []
price = 112.0
for cyc in range(4):
    for _ in range(4):   # up leg (lower high each cycle)
        rows.append((price, price + 0.5, price - 0.1, price + 0.4)); price += 0.4
    for _ in range(4):   # down leg (lower low each cycle)
        rows.append((price, price + 0.1, price - 0.7, price - 0.6)); price -= 0.6
rows.append((price + 0.4, price + 0.5, price - 0.2, price - 0.3))  # bearish OB candidate
last_high = max(r[1] for r in rows[:-1])
rows.append((price, last_high + 1.0, price - 0.1, last_high + 0.5))  # CHoCH break bar
break_idx = len(rows) - 1
sigs = x.detect_h1(series(rows), StubBias("bullish"), StubBias("bullish"))
check("H1 bullish CHoCH signal at break bar",
      any(s.signal_index == break_idx and s.direction == +1 for s in sigs))
check("H1 bias filter blocks misaligned", not x.detect_h1(
    series(rows), StubBias("neutral"), StubBias("bullish")))


# --- H2: sweep of swing low + bullish displacement + 50% retrace ----------
rows = flat(20)
rows.append((99.2, 99.4, 98.5, 99.0))    # swing low bar
rows += flat(4)
rows.append((99.9, 100.1, 97.9, 99.8))   # sweep bar (below swing low)
rows.append((99.8, 101.2, 99.7, 101.0))  # displacement bar d
disp_idx = len(rows) - 1
rows.append((101.0, 101.1, 100.2, 100.3))  # retrace <= mid(100.4)
rows += flat(3, base=100.3)
sigs = x.detect_h2(series(rows), StubBias("bullish"))
hit = [s for s in sigs if s.signal_index == disp_idx + 1]
check("H2 sweep-reversal signal at retrace bar", len(hit) == 1 and hit[0].direction == +1)
check("H2 stop below sweep extreme", bool(hit) and hit[0].stop_level < 97.9)
check("H2 contrarian filter blocks aligned-with-sweep bias",
      not x.detect_h2(series(rows), StubBias("bearish")))


# --- Prefix invariance (no look-ahead): signals decided by bar t must be
# identical when the series is truncated right after t --------------------
def key(s):
    return (s.detector, s.signal_index, s.direction, s.object_id)


all_rows = rows  # H2 series doubles as the invariance case
full = series(all_rows)
cut = len(full) - 2
pref = full[:cut]
a = {key(s) for s in x.detect_h2(full, StubBias("bullish")) if s.signal_index < cut}
b = {key(s) for s in x.detect_h2(pref, StubBias("bullish"))}
check("H2 prefix invariance", a == b and len(a) >= 1)

# --- DRIFT: persistent 8-bar drift triggers, cooldown spaces signals -----
rows = []
p = 100.0
for _ in range(60):
    rows.append((p, p + 0.3, p - 0.1, p + 0.25))
    p += 0.25
drift_sigs = x.detect_drift(series(rows))
check("DRIFT signals on persistent drift",
      len(drift_sigs) >= 1 and all(s.direction == +1 for s in drift_sigs))
gaps = [b.signal_index - a.signal_index for a, b in zip(drift_sigs, drift_sigs[1:])]
check("DRIFT cooldown 20 bars between signals", all(g > 20 for g in gaps))
check("DRIFT silent on flat series",
      not x.detect_drift(series(flat(40, base=100.0))))

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
