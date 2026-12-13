#!/usr/bin/env python3
"""Write guard: nothing may be written under the frozen protocol directory.

The 2026-12-13 incident showed the harness could write into docs/protocol/.
Every tool that writes a result imports refuse_frozen() first.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

FROZEN_DIR = Path(r"C:\Users\Jordy\Documents\Production_Claude\FinceptTerminal\docs\protocol")


def refuse_frozen(path) -> Path:
    """Return the resolved path, or raise if it is inside the frozen directory."""
    resolved = Path(path).resolve()
    frozen = FROZEN_DIR.resolve()
    if resolved == frozen or frozen in resolved.parents:
        raise PermissionError(f"refusing to write under the frozen protocol directory: {resolved}")
    return resolved


def require_validation_unlock(unlock_path="VALIDATION_UNLOCKED") -> Path:
    """The validation slice is unreadable unless the decider's unlock file exists."""
    path = Path(unlock_path)
    if not path.exists():
        raise PermissionError(
            f"validation locked: {path} is missing (decider's written instruction required)")
    return path.resolve()


def _selftest() -> int:
    failures = 0
    try:
        refuse_frozen(FROZEN_DIR / "PRE-FNCPT-001_FINAL.md")
        print("FAIL frozen path accepted")
        failures += 1
    except PermissionError:
        print("PASS frozen path refused")
    try:
        refuse_frozen(FROZEN_DIR)
        print("FAIL frozen directory accepted")
        failures += 1
    except PermissionError:
        print("PASS frozen directory refused")
    allowed = refuse_frozen(Path(r"C:\Users\Jordy\Documents\Production_Claude\harness_out") / "x.json")
    print("PASS external path accepted:", allowed)
    try:
        require_validation_unlock(Path(tempfile.gettempdir()) / "no_such_unlock_token")
        print("FAIL missing unlock accepted"); failures += 1
    except PermissionError:
        print("PASS missing unlock refused")
    token = Path(tempfile.gettempdir()) / "VALIDATION_UNLOCKED_test"
    token.write_text("test", encoding="utf-8")
    try:
        require_validation_unlock(token)
        print("PASS present unlock accepted")
    finally:
        token.unlink()
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())
