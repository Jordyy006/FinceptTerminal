#!/usr/bin/env python3
"""Lot 3 guard: no silent fallback in size_position, refuse bad limits.

size_position without tick_size/tick_value must log an error and raise
ValueError (never silently size from the raw price distance).
validate_limits refuses incomplete/invalid parameters at startup.
Non-executing module: no orders, no persistence.
"""

import logging
import sys
from pathlib import Path

CUSTOM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CUSTOM / "trading_engines" / "risk"))

from risk import RiskLimits, check_limits, size_position, validate_limits  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


records = []


class _Capture(logging.Handler):
    def emit(self, record):
        records.append(record.getMessage())


logger = logging.getLogger("risk")
logger.addHandler(_Capture())
logger.setLevel(logging.ERROR)

limits = RiskLimits(max_risk_pct=1.0)

try:
    size_position(10_000, 1.1000, 1.0950, limits)
    check("missing ticks raises", False)
except ValueError:
    check("missing ticks raises", True)
check("missing ticks is logged as error",
      any("tick" in m.lower() for m in records))

try:
    size_position(10_000, 1.1000, 1.0950, limits, tick_size=0.00001)
    check("tick_value alone missing raises", False)
except ValueError:
    check("tick_value alone missing raises", True)

fx = size_position(10_000, 1.1000, 1.0950, limits,
                   tick_size=0.00001, tick_value=1.0)
check("with ticks sizing unchanged (0.2 lots)", abs(fx["volume"] - 0.2) < 1e-9)

try:
    validate_limits(RiskLimits())
    check("default limits accepted", True)
except ValueError:
    check("default limits accepted", False)

for kwargs, name in [
    ({"max_risk_pct": 0.0}, "zero max_risk_pct refused"),
    ({"max_daily_loss_pct": -1.0}, "negative daily loss refused"),
    ({"max_drawdown_pct": 0.0}, "zero drawdown refused"),
    ({"max_consecutive_losses": 0}, "zero consecutive losses refused"),
    ({"max_open_positions": 0}, "zero open positions refused"),
    ({"min_rr": -0.5}, "negative min_rr refused"),
]:
    try:
        validate_limits(RiskLimits(**kwargs))
        check(name, False)
    except ValueError:
        check(name, True)

try:
    size_position(10_000, 1.1000, 1.0950, limits,
                  tick_size=float("nan"), tick_value=1.0)
    check("NaN tick_size raises", False)
except ValueError:
    check("NaN tick_size raises", True)

try:
    validate_limits(RiskLimits(max_risk_pct=float("inf")))
    check("infinite max_risk_pct refused", False)
except ValueError:
    check("infinite max_risk_pct refused", True)

try:
    validate_limits(RiskLimits(max_drawdown_pct=float("nan")))
    check("NaN drawdown refused", False)
except ValueError:
    check("NaN drawdown refused", True)

nan_state = {"equity": float("nan"), "peak_equity": float("nan"),
             "daily_pnl": float("nan"), "consecutive_losses": 0,
             "open_positions": 0}
res = check_limits(nan_state, limits)
check("NaN account state refused", res["ok"] is False and "non-finite" in res["reason"])
res = check_limits({"equity": 10000.0, "peak_equity": 10000.0}, limits,
                   new_risk=float("nan"))
check("NaN new_risk refused", res["ok"] is False)
res = check_limits({"equity": float("inf"), "peak_equity": float("inf")}, limits)
check("infinite equity refused", res["ok"] is False)
res = check_limits({"equity": 12000.0, "peak_equity": 10000.0}, limits)
check("peak below equity refused", res["ok"] is False and "incoherent" in res["reason"])
res = check_limits({"equity": -5.0, "peak_equity": 100.0}, limits)
check("negative equity refused", res["ok"] is False)

for kwargs, name in [
    ({"max_risk_pct": "1"}, "string max_risk_pct refused by validate_limits"),
    ({"max_open_positions": 1.5}, "float max_open_positions refused by validate_limits"),
    ({"max_open_positions": True}, "bool max_open_positions refused by validate_limits"),
]:
    try:
        validate_limits(RiskLimits(**kwargs))
        check(name, False)
    except ValueError:
        check(name, True)

typed_cases = [
    ({"equity": "10000", "peak_equity": 10000.0}, 0.0, "string equity refused"),
    ({"equity": 10000.0, "peak_equity": 10000.0}, True, "bool new_risk refused"),
    ({"equity": 10000.0, "peak_equity": 10000.0, "consecutive_losses": -1}, 0.0,
     "negative consecutive_losses refused"),
    ({"equity": 10000.0, "peak_equity": 10000.0, "open_positions": -1}, 0.0,
     "negative open_positions refused"),
    ({"equity": 10000.0, "peak_equity": 10000.0, "open_positions": 1.5}, 0.0,
     "fractional open_positions refused"),
    ({"equity": 10000.0, "peak_equity": 10000.0}, -1.0, "negative new_risk refused"),
]
for st, nr, name in typed_cases:
    res = check_limits(st, limits, new_risk=nr)
    check(name, res["ok"] is False)

huge = 10 ** 400
res = check_limits({"equity": huge, "peak_equity": huge}, limits)
check("huge int equity refused without OverflowError", res["ok"] is False)
try:
    size_position(huge, 1.1000, 1.0950, limits, tick_size=0.00001, tick_value=1.0)
    check("huge int size_position raises ValueError", False)
except ValueError:
    check("huge int size_position raises ValueError", True)
except OverflowError:
    check("huge int size_position raises ValueError (not OverflowError)", False)
try:
    size_position(True, 1.1000, 1.0950, limits, tick_size=0.00001, tick_value=1.0)
    check("bool equity size_position refused", False)
except ValueError:
    check("bool equity size_position refused", True)
try:
    size_position("10000", 1.1000, 1.0950, limits, tick_size=0.00001, tick_value=1.0)
    check("string equity size_position refused", False)
except ValueError:
    check("string equity size_position refused", True)
try:
    validate_limits(RiskLimits(max_risk_pct=huge))
    check("huge int limit refused without OverflowError", False)
except ValueError:
    check("huge int limit refused without OverflowError", True)
except OverflowError:
    check("huge int limit refused without OverflowError (not OverflowError)", False)

res = check_limits(None, limits)
check("non-dict state refused", res["ok"] is False and "invalid account state" in res["reason"])
res = check_limits([1, 2], limits)
check("list state refused", res["ok"] is False)
res = check_limits({"equity": 0.0, "peak_equity": 0.0}, limits, new_risk=0.0)
check("zero equity refused", res["ok"] is False)
try:
    size_position(1e308, 1.1000, 1.0950, RiskLimits(max_risk_pct=1e308),
                  tick_size=0.00001, tick_value=1.0)
    check("overflow sizing result raises", False)
except ValueError:
    check("overflow sizing result raises", True)
try:
    size_position(10_000, 1.1000, 1.0950, RiskLimits(max_risk_pct=0.0),
                  tick_size=0.00001, tick_value=1.0)
    check("invalid limits refused inside size_position", False)
except ValueError:
    check("invalid limits refused inside size_position", True)

healthy = {"equity": 10000.0, "peak_equity": 10000.0}
for bad_limits, name in [
    (RiskLimits(max_daily_loss_pct=float("nan")), "NaN daily limit refused in check_limits"),
    (RiskLimits(max_risk_pct=True), "bool risk pct refused in check_limits"),
    (RiskLimits(max_drawdown_pct=float("inf")), "infinite drawdown refused in check_limits"),
    (RiskLimits(max_risk_pct="1"), "string risk pct refused in check_limits"),
]:
    res = check_limits(healthy, bad_limits, new_risk=10.0)
    check(name, res["ok"] is False)
res = check_limits(healthy, None)
check("None limits refused in check_limits", res["ok"] is False)
try:
    size_position(10_000, 1.1000, 1.0950, None, tick_size=0.00001, tick_value=1.0)
    check("None limits refused in size_position", False)
except ValueError:
    check("None limits refused in size_position", True)
res = check_limits({"equity": 1e308, "peak_equity": 1e308},
                   RiskLimits(max_risk_pct=1e308), new_risk=1e308)
check("non-finite risk budget refused in check_limits", res["ok"] is False)

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
