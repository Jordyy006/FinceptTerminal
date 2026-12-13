#!/usr/bin/env python3
"""Guard (main): C++ monitor surfaces carry the no-edge phrase.

Source-level check only: rendered-UI verification requires running the
application (not claimed here).
"""

import sys
from pathlib import Path

QT_ROOT = Path(__file__).resolve().parents[3]
PHRASE = "aucun avantage statistique démontré"
failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


for rel, name in [
    ("src/screens/monitor/MonitorScreen.cpp", "MonitorScreen C++"),
    ("src/monitor/MonitorNotification.cpp", "MonitorNotification C++"),
]:
    text = (QT_ROOT / rel).read_text(encoding="utf-8", errors="ignore")
    check(f"{name} carries disclaimer", PHRASE in text)

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
