"""Timeframe-adaptive rule parameters (FQI-002-10 Lot A).

Principle: the DURATION is the invariant, not the bar count. Every
detector parameter originally expressed in M15 bars is converted here
from a duration in minutes through a pure, deterministic function,
frozen before any data is seen. No value in this module was fitted on
results; each (rule, timeframe) pair is a distinct variant that counts
toward multiplicity if it ever becomes confirmatory.

Declared timeframes: M1, M5, M15, H1. Anything else is refused.

Conversion: bars = ceil(duration_minutes / tf_minutes), minimum 1.
When the duration is not divisible by the timeframe, the conversion is
approximate (rounded up) and `is_exact` reports it - approximate
variants are distinct hypotheses, never silent equivalents.

M1 specifics (declared, handled by callers/harness, not hidden here):
(a) spread relative to ATR is far larger on M1 - the frozen cost guard
    (cost_R <= 0.15) applies per timeframe and will exclude most M1
    setups; that is intended behaviour, not a tuning knob.
(b) zero-range / zero-volume bars carry no information: detectors must
    not emit from them (enforced by range-based logic in the detectors).
(c) M1 history available from this broker is short (months, not years):
    no long M1 calibration exists; treat M1 evidence as thin.
(d) latency/slippage favour higher timeframes; the harness slippage
    constant stays as declared in calibration_eval (not TF-scaled here).
(e) over-signalling: cooldowns are duration-based (see DRIFT), and FVG
    age caps are duration-based, which bounds signal rates per hour
    across timeframes by construction.

ATR period stays bar-based (14) on every timeframe: an ATR estimator
needs samples, and 14 bars is the frozen convention of the engine -
documented exception to duration conversion, not a fitted value.
"""

from __future__ import annotations

import math

TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "H1": 60}
CONFIRM_LADDER_MINUTES = (1, 5, 15, 60, 240)  # M1, M5, M15, H1, H4

# Durations in minutes, derived from the frozen M15 definitions:
#   H1: OB recency 20 M15 bars = 300 min.
#   H2: sweep lookback 3 bars = 45 min; trigger window 5 bars = 75 min.
#   H3: FVG max age 50 bars = 750 min.
#   TREND: breakout lookback 20 H1 bars = 1200 min (its own spec TF).
#   DRIFT: window 8 M15 bars = 120 min; cooldown 20 bars = 300 min.
#   COMMON: outcome horizon 20 M15 bars = 300 min.
DURATION_PARAMS_MINUTES = {
    ("H1", "ob_recency"): 300,
    ("H2", "sweep_lookback"): 45,
    ("H2", "trigger_window"): 75,
    ("H3", "max_age"): 750,
    ("TREND", "breakout_lookback"): 1200,
    ("DRIFT", "window"): 120,
    ("DRIFT", "cooldown"): 300,
    ("COMMON", "horizon"): 300,
}

# Bar-based constants (not durations): ATR estimator period, and the
# confirmation multiples of the frozen design (H4 = 16x M15, H1 = 4x).
BAR_PARAMS = {
    ("COMMON", "atr_period"): 14,
}
CONFIRM_MULTIPLES = (4, 16)  # first/second confirmation timeframe multiples
STALE_FACTOR = 2.0           # close age > 2 x TF duration => stale (mtf.py)


def minutes(tf: str) -> int:
    try:
        return TF_MINUTES[tf]
    except KeyError:
        raise ValueError(f"undeclared timeframe {tf!r}; declared: {sorted(TF_MINUTES)}") from None


def bars_for(rule: str, param: str, tf: str) -> int:
    """Bars for one parameter on `tf` (duration params converted, bar
    params returned as-is). Raises ValueError for undeclared inputs."""
    mins = minutes(tf)
    if (rule, param) in BAR_PARAMS:
        return BAR_PARAMS[(rule, param)]
    key = (rule, param)
    if key not in DURATION_PARAMS_MINUTES:
        raise ValueError(f"unknown parameter {key}; known: "
                         f"{sorted(set(DURATION_PARAMS_MINUTES) | set(BAR_PARAMS))}")
    return max(1, math.ceil(DURATION_PARAMS_MINUTES[key] / mins))


def is_exact(rule: str, param: str, tf: str) -> bool:
    """True when the duration divides evenly into this timeframe."""
    if (rule, param) in BAR_PARAMS:
        return True
    return DURATION_PARAMS_MINUTES[(rule, param)] % minutes(tf) == 0


def confirm_minutes(signal_tf: str, multiple: int) -> int:
    """Confirmation timeframe duration for a signal timeframe.

    Returns the smallest declared ladder duration >= multiple x signal
    duration (exact when a ladder rung equals the multiple)."""
    target = multiple * minutes(signal_tf)
    for rung in CONFIRM_LADDER_MINUTES:
        if rung >= target:
            return rung
    raise ValueError(f"no confirmation rung for {multiple}x{signal_tf}")


def stale_minutes(tf: str) -> float:
    """A bar is stale when its close age exceeds this (mtf stale factor)."""
    return STALE_FACTOR * minutes(tf)
