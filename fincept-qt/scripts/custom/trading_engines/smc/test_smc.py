"""Unit tests for the deterministic SMC engine, MTF confluence and validator.

Run:  python -m pytest fincept-qt/scripts/custom/trading_engines -q
  or: python fincept-qt/scripts/custom/trading_engines/smc/test_smc.py
"""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKTEST = os.path.join(os.path.dirname(_HERE), "backtesting")
for _p in (_HERE, _BACKTEST):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from smc import (  # noqa: E402
    Candle, StructureEvent, analyze, displacement, fair_value_gaps,
    market_structure, session_of, swing_points,
)
from mtf import analyze_mtf  # noqa: E402
from replay import Replayer  # noqa: E402
from validator import CAUTION, REJECT, VALID, validate  # noqa: E402


def mk(prices, tf="M1", hour=10):
    return [Candle("EURUSD", tf, f"2026-11-30T{hour:02d}:{i:02d}:00Z",
                   p, p + 0.0005, p - 0.0005, p + 0.0002)
            for i, p in enumerate(prices)]


def test_swing_detection():
    # Peak at 1.2 (HH) then trough at 0.8 (LL) with a 1-candle fractal.
    c = mk([1.0, 1.2, 1.1, 0.9, 0.8, 1.0])
    swings = swing_points(c, 1, 1)
    kinds = {s.kind for s in swings}
    assert "HH" in kinds
    assert "LL" in kinds


def test_fvg():
    c = [
        Candle("EURUSD", "M1", "2026-11-30T10:00:00Z", 1.000, 1.001, 0.999, 1.0005),
        Candle("EURUSD", "M1", "2026-11-30T10:01:00Z", 1.001, 1.004, 1.000, 1.0035),
        Candle("EURUSD", "M1", "2026-11-30T10:02:00Z", 1.004, 1.006, 1.003, 1.0055),
    ]
    zones = fair_value_gaps(c)
    assert any(z.kind == "fvg" and z.direction == "bullish" for z in zones)


def test_structure_bos():
    c = mk([1.0, 1.1, 1.2, 1.15, 1.05, 1.25])
    ev = market_structure(c, 1, 1)
    assert ev
    assert all(e.kind in ("BOS", "CHOCH") for e in ev)


def test_displacement_fires_on_impulse():
    prices = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.3]
    c = [Candle("EURUSD", "M1", f"2026-11-30T10:0{i}:00Z",
                p, p + 0.0005, p - 0.0005, p + 0.0005) for i, p in enumerate(prices)]
    c[-1] = Candle("EURUSD", "M1", "2026-11-30T10:06:00Z", 1.0, 1.002, 0.999, 1.002)
    assert displacement(c, lookback=5, mult=1.5)


def test_session_buckets():
    assert session_of("2026-11-30T03:00:00Z") == "asia"
    assert session_of("2026-11-30T10:00:00Z") == "london"
    assert session_of("2026-11-30T18:00:00Z") == "newyork"


def _snap(**over):
    base = {"structure": [], "liquidity": {"swept_high": False, "swept_low": False},
            "displacement": [], "order_blocks": [], "fvgs": [], "session": "london"}
    base.update(over)
    return base


def test_validator_reject_on_invalidating_structure():
    snap = _snap(structure=[StructureEvent("BOS", "bearish", 3, 1.1)])
    spec = {"require": {"structure": ["BOS"]}, "invalidate": {"structure": ["BOS"]}}
    res = validate({"M1": mk([1.0, 1.1])}, {"M1": snap}, spec)
    assert res["status"] == REJECT
    assert res["blockers"]


def test_validator_caution_when_requirement_missing():
    spec = {"require": {"structure": ["CHOCH"]}}
    res = validate({"M1": mk([1.0, 1.1])}, {"M1": _snap()}, spec)
    assert res["status"] == CAUTION


def test_validator_valid_when_all_present():
    snap = _snap(displacement=[3])
    spec = {"require": {"displacement": True}}
    res = validate({"M1": mk([1.0, 1.1])}, {"M1": snap}, spec)
    assert res["status"] == VALID


def test_validator_no_data_rejects():
    assert validate({}, {}, {"require": {}})["status"] == REJECT


def test_mtf_confirmation_is_lowest_timeframe():
    res = analyze_mtf({"H1": mk([1.0, 1.1, 1.2, 1.1, 1.3], "H1"),
                       "M15": mk([1.0, 1.1, 1.2, 1.1, 1.3], "M15")})
    assert res["confirm_timeframe"] == "M15"


def test_mtf_worst_timeframe_wins():
    snap_m1 = _snap()
    snap_m5 = _snap(displacement=[3])
    spec = {"require": {"displacement": True}}
    res = validate({"M1": mk([1.0, 1.1]), "M5": mk([1.0, 1.1], "M5")},
                   {"M1": snap_m1, "M5": snap_m5}, spec)
    assert res["status"] == CAUTION
    assert res["confirm_timeframe"] == "M1"


def test_replay_masks_future():
    c = mk([1.0, 1.1, 1.2, 1.3, 1.4])
    r = Replayer(c)
    seen = r.visible()
    assert len(seen) == 1
    seen = r.step(2)
    assert len(seen) == 3
    assert seen[-1] is c[2]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("all tests passed")
