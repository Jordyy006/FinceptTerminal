#!/usr/bin/env python3
"""Exploratory screening of synthetic indices (NOT confirmatory).

Decider request 2026-12-16: test the other MT5 synthetics (Jump,
Volatility plain/1s, Ladder) over the same frozen calibration window
and geometry as calibration_eval, one perimeter per symbol. This is
screening only: 17 symbols x 3 detectors = 51 looks outside the frozen
N=6 multiplicity budget. Nothing here can be promoted or locked; any
follow-up on a name found here requires a fresh protocol/amendment and
a virgin validation tranche. Bootstrap draws reduced to 2000
(declared exploratory deviation from the frozen 10000).
"""

from pathlib import Path
import sys

HERE = Path(__file__).resolve()
for p in (str(HERE.parent), str(HERE.parents[1] / "trading_engines/smc")):
    if p not in sys.path:
        sys.path.insert(0, p)

import calibration_eval as ce  # noqa: E402

SYMBOLS = [
    "Jump 10 Index", "Jump 25 Index", "Jump 50 Index", "Jump 75 Index",
    "Jump 100 Index",
    "Ladder Volatility Down Index", "Ladder Volatility Up Index",
    "Volatility 10 Index", "Volatility 10 (1s) Index",
    "Volatility 25 Index", "Volatility 25 (1s) Index",
    "Volatility 50 Index", "Volatility 50 (1s) Index",
    "Volatility 75 Index", "Volatility 75 (1s) Index",
    "Volatility 100 Index", "Volatility 100 (1s) Index",
]

ce.COLLECTION_DIR = (ce.REPO.parents[1] / "SMC-LONG-HISTORY"
                     / "PRE-FNCPT-002-synth-explore")
ce.REPORT_NAME = "synth_explore_report_v1.json"
ce.BOOTSTRAP_DRAWS = 2000
ce.PERIMETERS = {
    f"EXP{i + 1:02d}": {"symbols": [s], "delta": 0.10}
    for i, s in enumerate(SYMBOLS)
}

if __name__ == "__main__":
    print("EXPLORATORY screening - not confirmatory, nothing promotable")
    raise SystemExit(ce.main())
