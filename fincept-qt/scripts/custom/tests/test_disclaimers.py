#!/usr/bin/env python3
"""Guard: every SMC verdict surface carries the no-edge disclaimer.

Fails if the exact phrase disappears from the importer-visible constants,
validator outputs, scanner notification text, mtf output, monitor
qualification constant, analyst research outputs (source wiring), or
agent prompts (source wiring).
"""

import sys
from pathlib import Path

CUSTOM = Path(__file__).resolve().parents[1]
for p in (CUSTOM / "trading_engines" / "smc", CUSTOM / "ai_agents",
          CUSTOM / "trading_engines" / "risk", CUSTOM):
    sys.path.insert(0, str(p))

PHRASE = "aucun avantage statistique démontré"
failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


import validator  # noqa: E402
import scanner  # noqa: E402
import mtf  # noqa: E402
import monitor_qualification  # noqa: E402

check("validator.DISCLAIMER", PHRASE in validator.DISCLAIMER)
check("scanner.DISCLAIMER", PHRASE in scanner.DISCLAIMER)
check("mtf.DISCLAIMER", PHRASE in mtf.DISCLAIMER)
check("monitor_qualification.DISCLAIMER", PHRASE in monitor_qualification.DISCLAIMER)
check("validate() carries disclaimer",
      PHRASE in validator.validate({}, {}, {})["disclaimer"])
check("validate_roles() carries disclaimer",
      PHRASE in validator.validate_roles({}, {}, {})["disclaimer"])
check("mtf.analyze_mtf({}) carries disclaimer",
      PHRASE in mtf.analyze_mtf({})["disclaimer"])
msg = scanner.notification_text(
    [{"symbol": "X", "timeframe": "M15", "bias": "bullish",
      "verdict": "VALID", "score": 1.0}])
check("scanner notification carries disclaimer", PHRASE in msg["message"])
analyst_src = (CUSTOM / "analyst.py").read_text(encoding="utf-8")
check("analyst research outputs carry disclaimer",
      analyst_src.count('"disclaimer": SMC_DISCLAIMER') >= 2)
engine_src = (CUSTOM / "ai_agents" / "agent_engine.py").read_text(encoding="utf-8")
check("agent prompts carry disclaimer", engine_src.count(PHRASE) >= 2)

qt_root = CUSTOM.parents[1]
check("MonitorScreen C++ carries disclaimer",
      "aucun avantage statistique" in (qt_root / "src" / "screens" / "monitor" / "MonitorScreen.cpp").read_text(encoding="utf-8", errors="ignore"))
check("MonitorNotification C++ carries disclaimer",
      "aucun avantage statistique" in (qt_root / "src" / "monitor" / "MonitorNotification.cpp").read_text(encoding="utf-8", errors="ignore"))
print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
