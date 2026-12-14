#!/usr/bin/env python3
"""Write guard and validation unlock gate.

Nothing may be written under any ``docs/protocol`` directory: the guard
refuses the configured frozen directory (env ``FINCEPT_FROZEN_DIR`` or the
main worktree default) and, in any worktree, any path containing a
``docs/protocol`` segment pair (2026-12-13 incident: a harness-relative
``docs/protocol`` path was not covered by the main-worktree absolute path).

The unlock token is single-use and bound: ``require_validation_unlock``
checks existence plus, when bound, ``protocol=<id>`` / ``commit=<sha>``
lines; ``consume_validation_unlock`` renames the token before any read.
Every tool that writes a result imports refuse_frozen() first.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

def _default_frozen_dir() -> Path:
    env = os.environ.get("FINCEPT_FROZEN_DIR")
    if env:
        return Path(env)
    # Repo root is four parents above fincept-qt/scripts/custom/tools.
    return Path(__file__).resolve().parents[4] / "docs" / "protocol"


FROZEN_DIR = _default_frozen_dir()


def refuse_frozen(path) -> Path:
    """Return the resolved path, or raise if inside any docs/protocol dir."""
    resolved = Path(path).resolve()
    frozen = FROZEN_DIR.resolve()
    if resolved == frozen or frozen in resolved.parents:
        raise PermissionError(f"refusing to write under the frozen protocol directory: {resolved}")
    parts = [part.lower() for part in resolved.parts]
    if any(parts[i] == "docs" and parts[i + 1] == "protocol"
           for i in range(len(parts) - 1)):
        raise PermissionError(f"refusing to write under a docs/protocol directory: {resolved}")
    return resolved


def require_validation_unlock(unlock_path="VALIDATION_UNLOCKED", protocol=None,
                                commit=None) -> Path:
    """Unlock gate: token must exist and, when bound, name protocol/commit.

    Binding lines expected in the token file: ``protocol=<id>`` and
    ``commit=<sha>``. Unbound (legacy) calls check existence only.
    """
    path = Path(unlock_path)
    if not path.exists():
        raise PermissionError(
            f"validation locked: {path} is missing (decider's written instruction required)")
    if protocol is not None or commit is not None:
        lines = {ln.strip() for ln in
                 path.read_text(encoding="utf-8", errors="ignore").splitlines()}
        if protocol is not None and f"protocol={protocol}" not in lines:
            raise PermissionError(
                f"validation locked: unlock token is not bound to protocol {protocol}")
        if commit is not None and f"commit={commit}" not in lines:
            raise PermissionError(
                f"validation locked: unlock token is not bound to commit {commit}")
    return path.resolve()


def consume_validation_unlock(unlock_path) -> Path:
    """Single-use: rename the token to ``<name>.consumed-<epoch>``.

    Call only after require+refuse checks pass, before any validation data
    is opened, so a second execution with the same token is refused.
    """
    path = Path(unlock_path)
    if not path.exists():
        raise PermissionError(
            f"validation locked: {path} is missing or already consumed")
    consumed = path.with_name(f"{path.name}.consumed-{int(time.time())}")
    counter = 0
    while consumed.exists():
        counter += 1
        consumed = path.with_name(f"{path.name}.consumed-{int(time.time())}-{counter}")
    path.rename(consumed)
    return consumed.resolve()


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
    allowed = refuse_frozen(Path(tempfile.gettempdir()) / "harness_out" / "x.json")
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
    seg = Path(tempfile.gettempdir()) / "wt" / "docs" / "protocol" / "x.json"
    try:
        refuse_frozen(seg)
        print("FAIL docs/protocol segment accepted"); failures += 1
    except PermissionError:
        print("PASS docs/protocol segment refused (any worktree)")
    bound = Path(tempfile.gettempdir()) / "VALIDATION_UNLOCKED_bound"
    bound.write_text("protocol=PRE-FNCPT-001\ncommit=abc123\n", encoding="utf-8")
    try:
        require_validation_unlock(bound, protocol="PRE-FNCPT-001", commit="abc123")
        print("PASS bound token accepted")
    except PermissionError:
        print("FAIL bound token refused"); failures += 1
    try:
        require_validation_unlock(bound, protocol="PRE-FNCPT-001", commit="deadbeef")
        print("FAIL wrong-commit token accepted"); failures += 1
    except PermissionError:
        print("PASS wrong-commit token refused")
    consumed = consume_validation_unlock(bound)
    print("PASS token consumed ->", consumed.name)
    try:
        require_validation_unlock(bound)
        print("FAIL consumed token accepted again"); failures += 1
    except PermissionError:
        print("PASS consumed token refused on reuse")
    consumed.unlink()
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())
