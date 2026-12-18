#!/usr/bin/env python3
"""FQI-002-10 Lot D: sizing on allocated capital (pure, fail-closed)."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "scripts/custom/tools"))

import risk_sizing as rs  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(name)


BASE = dict(capital_allocated=1000.0, equity=10000.0, risk_pct=0.25,
            entry_price=3000.0, stop_price=2984.0,   # risk distance 16.0
            tick_size=0.01, tick_value=0.01,          # $16 per lot risk
            vol_min=0.01, vol_step=0.01, vol_max=50.0)


def size(**kw):
    args = dict(BASE)
    args.update(kw)
    return rs.size_position(**args)


r = size()
check("allocated 1000, 0.25% -> $2.50 risk / $16 per lot -> 0.15 lots",
      r.ok and abs(r.lots - 0.15) < 1e-9, f"lots={r.lots}")
r = size(capital_allocated=50.0)
check("allocated 50, 0.25% -> $0.125 risk -> refused below vol_min",
      not r.ok and r.lots == 0.0 and "exceeds risk budget" in r.reason,
      f"lots={r.lots} reason={r.reason!r}")
r = size(capital_allocated=10000.0)
check("allocated 10000, 0.25% -> 1.56 lots (floor to step)",
      r.ok and abs(r.lots - 1.56) < 1e-9, f"lots={r.lots}")
r = size(equity=20.0, capital_allocated=1000.0)
check("equity below allocated caps effective capital (refused)",
      not r.ok and r.effective_capital == 20.0)
r = size(capital_allocated=500.0, stop_price=2999.0)
check("tight stop 1.0 -> many lots, capped by vol_max math (floor step)",
      r.ok and r.lots >= 0.01, f"lots={r.lots}")
r = size(vol_max=0.05, capital_allocated=100000.0, equity=100000.0)
check("vol_max caps (never above broker max)", r.ok and r.lots == 0.05)

for name, kw in [
    ("zero allocated", dict(capital_allocated=0.0)),
    ("negative equity", dict(equity=-5.0)),
    ("zero tick value", dict(tick_value=0.0)),
    ("risk_pct 0", dict(risk_pct=0.0)),
    ("risk_pct 50 (insane)", dict(risk_pct=50.0)),
    ("zero stop distance", dict(stop_price=3000.0)),
    ("NaN entry", dict(entry_price=float("nan"))),
    ("inf vol_max", dict(vol_max=float("inf"))),
]:
    r = size(**kw)
    check(f"refused: {name}", not r.ok and r.lots == 0.0, r.reason)

mr = rs.min_risk_at_min_volume(stop_distance=16.0, tick_size=0.01,
                               tick_value=0.01, vol_min=0.01)
check("min risk at vol_min = $0.16", abs(mr - 0.16) < 1e-9, str(mr))
mc = rs.min_capital_for(16.0, 0.01, 0.01, 0.01, 0.25)
check("min capital for 0.25% = $64", abs(mc - 64.0) < 1e-6, str(mc))
mc1 = rs.min_capital_for(16.0, 0.01, 0.01, 0.01, 1.0)
check("min capital for 1% = $16", abs(mc1 - 16.0) < 1e-9, str(mc1))

check("daily loss: -1.9% of allocated ok",
      rs.daily_loss_ok(-19.0, 1000.0, 10000.0))
check("daily loss: -2.1% of allocated blocked",
      not rs.daily_loss_ok(-21.0, 1000.0, 10000.0))
check("daily loss uses allocated (100), not equity (10000)",
      not rs.daily_loss_ok(-3.0, 100.0, 10000.0))

raised = False
try:
    rs.effective_capital(0.0, 100.0)
except ValueError:
    raised = True
check("effective_capital refuses zero allocated", raised)

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
