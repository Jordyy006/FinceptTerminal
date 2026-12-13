#!/usr/bin/env python3
"""Provenance binding (future protocols): recomputation and tamper refusal.

Runs provenance.py --selftest on a synthetic tree; no validation data,
no runner invocation, no token consumption.
"""

import subprocess
import sys
from pathlib import Path

CUSTOM = Path(__file__).resolve().parents[1]
failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


out = subprocess.run(
    [sys.executable, str(CUSTOM / "tools" / "provenance.py"), "--selftest"],
    capture_output=True, text=True, timeout=120)
check("provenance selftest passes", out.returncode == 0)
check("provenance selftest reports 0 failures",
      "0 failure(s)" in out.stdout)

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
