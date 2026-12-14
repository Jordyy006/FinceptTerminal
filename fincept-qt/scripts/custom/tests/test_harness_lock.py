#!/usr/bin/env python3
"""Lot B guard: multi-worktree write refusal, bound token, single-use.

Never opens validation data: the runner is only invoked with a missing
token (exit 2) or with a bound dummy token plus a frozen-segment output
(refused before any read or consumption, by code order in main()).
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

CUSTOM = Path(__file__).resolve().parents[1]
REPO_ROOT = CUSTOM.parents[2]
sys.path.insert(0, str(CUSTOM / "tools"))

from path_guard import (consume_validation_unlock, refuse_frozen,  # noqa: E402
                        require_validation_unlock)
from provenance import (DEFAULT_CRITICAL_FILES, DEFAULT_ENGINE_FILES,  # noqa: E402
                        binding_lines, compute_provenance)

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


tmp = Path(tempfile.mkdtemp(prefix="harness_lock_"))

seg_out = tmp / "anyworktree" / "docs" / "protocol" / "out.json"
try:
    refuse_frozen(seg_out)
    check("docs/protocol segment refused (other worktree)", False)
except PermissionError:
    check("docs/protocol segment refused (other worktree)", True)
check("plain temp output allowed", refuse_frozen(tmp / "out.json").name == "out.json")

token = tmp / "VALIDATION_UNLOCKED_test"
token.write_text("protocol=PRE-FNCPT-001\ncommit=abc123\n", encoding="utf-8")
try:
    require_validation_unlock(token, protocol="PRE-FNCPT-001", commit="abc123")
    check("bound token accepted", True)
except PermissionError:
    check("bound token accepted", False)
try:
    require_validation_unlock(token, protocol="PRE-FNCPT-001", commit="deadbeef")
    check("wrong commit refused", False)
except PermissionError:
    check("wrong commit refused", True)
try:
    require_validation_unlock(token, protocol="PRE-FNCPT-002")
    check("wrong protocol refused", False)
except PermissionError:
    check("wrong protocol refused", True)

consumed = consume_validation_unlock(token)
check("token consumed (renamed, original gone)",
      consumed.exists() and not token.exists())
try:
    require_validation_unlock(token, protocol="PRE-FNCPT-001", commit="abc123")
    check("consumed token refused on reuse", False)
except PermissionError:
    check("consumed token refused on reuse", True)

runner = CUSTOM / "tools" / "run_validation.py"
clean_env = {k: v for k, v in os.environ.items()
             if k not in ("PYTHONPATH", "FINCEPT_SNAPSHOT_DIR")}
missing = subprocess.run(
    [sys.executable, str(runner), "--unlock", str(tmp / "no_such_token"),
     "--protocol", "PRE-FNCPT-001", "--bind-commit", "abc123"],
    capture_output=True, text=True, timeout=120, env=clean_env)
check("runner without token exits 2", missing.returncode == 2)

prov = compute_provenance(REPO_ROOT, DEFAULT_CRITICAL_FILES, DEFAULT_ENGINE_FILES)
dummy = tmp / "VALIDATION_UNLOCKED_dummy"
dummy.write_text("\n".join(binding_lines(prov, "PRE-FNCPT-001")) + "\n",
                 encoding="utf-8")
frozen_out = tmp / "docs" / "protocol" / "out.json"
try:
    require_validation_unlock(dummy, protocol="PRE-FNCPT-001",
                              commit=prov["harness_commit"])
    check("dummy token passes binding verification", True)
except PermissionError:
    check("dummy token passes binding verification", False)

refused = subprocess.run(
    [sys.executable, str(runner), "--unlock", str(dummy),
     "--protocol", "PRE-FNCPT-001",
     "--bind-commit", prov["harness_commit"], "--out", str(frozen_out)],
    capture_output=True, text=True, timeout=120, env=clean_env)
check("runner frozen-segment output exits 2", refused.returncode == 2)
check("refusal reason is the docs/protocol path",
      "docs/protocol" in refused.stdout)
check("refused runner consumed nothing and wrote nothing",
      dummy.exists() and not frozen_out.exists())

mismatch_token = tmp / "VALIDATION_UNLOCKED_mismatch"
mismatch_token.write_text("\n".join(binding_lines(prov, "PRE-FNCPT-001")) + "\n",
                          encoding="utf-8")
ok_out = tmp / "ok_out.json"
mismatch = subprocess.run(
    [sys.executable, str(runner), "--unlock", str(mismatch_token),
     "--protocol", "PRE-FNCPT-001",
     "--bind-commit", prov["harness_commit"],
     "--pin-sha256", "0" * 64, "--out", str(ok_out)],
    capture_output=True, text=True, timeout=120, env=clean_env)
check("pin mismatch refused before consumption/read",
      mismatch.returncode == 2
      and "does not match recomputed digest" in mismatch.stdout)
check("pin-mismatch token unconsumed, no output written",
      mismatch_token.exists() and not ok_out.exists())

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
