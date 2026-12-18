#!/usr/bin/env python3
"""FQI-002-10 Lot A: timeframe parameter conversion guards (no data)."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "scripts/custom/trading_engines/smc"))

import timeframe_params as tp  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


def raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


# Exact conversions (duration divisible by the timeframe).
check("H3 max_age M15 = 50", tp.bars_for("H3", "max_age", "M15") == 50)
check("H3 max_age M1 = 750", tp.bars_for("H3", "max_age", "M1") == 750)
check("H3 max_age M5 = 150", tp.bars_for("H3", "max_age", "M5") == 150)
check("H2 trigger M15 = 5", tp.bars_for("H2", "trigger_window", "M15") == 5)
check("H2 sweep M1 = 45", tp.bars_for("H2", "sweep_lookback", "M1") == 45)
check("DRIFT window M15 = 8", tp.bars_for("DRIFT", "window", "M15") == 8)
check("DRIFT cooldown H1 = 5", tp.bars_for("DRIFT", "cooldown", "H1") == 5)
check("COMMON horizon M5 = 60", tp.bars_for("COMMON", "horizon", "M5") == 60)
check("TREND lookback H1 = 20", tp.bars_for("TREND", "breakout_lookback", "H1") == 20)

# Ceil conversion where not divisible, flagged approximate.
check("H2 sweep H1 = ceil(45/60) = 1", tp.bars_for("H2", "sweep_lookback", "H1") == 1)
check("H2 sweep H1 not exact", not tp.is_exact("H2", "sweep_lookback", "H1"))
check("H3 max_age M1 exact", tp.is_exact("H3", "max_age", "M1"))

# Duration invariance: bars * minutes == duration where exact.
for (rule, param), dur in tp.DURATION_PARAMS_MINUTES.items():
    for tf, mins in tp.TF_MINUTES.items():
        if dur % mins == 0:
            assert tp.bars_for(rule, param, tf) * mins == dur, (rule, param, tf)
check("duration invariance holds on every exact TF", True)

# ATR period is the documented bar-based exception (14 on every TF).
check("ATR period 14 bars on all TFs",
      all(tp.bars_for("COMMON", "atr_period", tf) == 14 for tf in tp.TF_MINUTES))

# Confirmation ladder.
check("confirm M15 x4 = H1 (60)", tp.confirm_minutes("M15", 4) == 60)
check("confirm M15 x16 = H4 rung (240)", tp.confirm_minutes("M15", 16) == 240)
check("confirm M1 x4 rounds up to M5 rung (5)", tp.confirm_minutes("M1", 4) == 5)
check("confirm M5 x4 rounds up to H1 rung (60)", tp.confirm_minutes("M5", 4) == 60)

# Staleness.
check("stale M1 = 2 min", tp.stale_minutes("M1") == 2.0)
check("stale H1 = 120 min", tp.stale_minutes("H1") == 120.0)

# Refusals (fail-closed on undeclared inputs).
check("undeclared TF refused", raises(lambda: tp.minutes("M3")))
check("daily TF refused (not declared)", raises(lambda: tp.bars_for("H3", "max_age", "D1")))
check("unknown rule refused", raises(lambda: tp.bars_for("H9", "window", "M15")))
check("unknown param refused", raises(lambda: tp.bars_for("H3", "nope", "M15")))
check("confirm beyond ladder refused", raises(lambda: tp.confirm_minutes("H1", 16)))

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
