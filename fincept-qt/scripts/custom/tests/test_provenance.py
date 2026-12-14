#!/usr/bin/env python3
"""Provenance binding (future protocols): selftest + real tamper integration.

The integration copies the runner tree to a temp git repo, binds a token
to its provenance, then modifies a hashed dependency (trade_pipeline.py)
and proves the copied runner refuses (exit 2) before consuming the token
or writing anything. No validation data is opened.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CUSTOM = Path(__file__).resolve().parents[1]
REPO_ROOT = CUSTOM.parents[2]
sys.path.insert(0, str(CUSTOM / "tools"))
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

from provenance import (DEFAULT_CRITICAL_FILES, DEFAULT_ENGINE_FILES,  # noqa: E402
                        binding_lines, compute_provenance, pin_digest)

tmp_root = Path(tempfile.mkdtemp(prefix="prov_integration_"))
for rel in DEFAULT_CRITICAL_FILES + DEFAULT_ENGINE_FILES:
    dest = tmp_root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO_ROOT / rel, dest)
for _extra in ("fincept-qt/scripts/custom/trading_engines/smc/zone_select.py",):
    _dest = tmp_root / _extra
    _dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO_ROOT / _extra, _dest)
(tmp_root / ".gitignore").write_text(
    "VALIDATION_UNLOCKED*\n__pycache__/\n*.pyc\n", encoding="utf-8")
for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t.t"],
            ["git", "config", "user.name", "t"], ["git", "add", "-A"],
            ["git", "commit", "-qm", "init"]):
    subprocess.run(cmd, cwd=tmp_root, check=True, capture_output=True)

cli = subprocess.run(
    [sys.executable, str(CUSTOM / "tools" / "provenance.py"), "--repo",
     str(REPO_ROOT), "--protocol", "PRE-FNCPT-002"],
    capture_output=True, text=True, timeout=120)
check("documented CLI works without --critical/--engine",
      cli.returncode == 0 and "pin_sha256=" in cli.stdout
      and "commit=" in cli.stdout)

prov = compute_provenance(tmp_root, DEFAULT_CRITICAL_FILES, DEFAULT_ENGINE_FILES)
check("integration provenance known and clean",
      prov["harness_commit"] != "unknown" and prov["working_tree_clean"])
token = tmp_root / "VALIDATION_UNLOCKED_integration"
token.write_text("\n".join(binding_lines(prov, "PRE-FNCPT-002")) + "\n",
                 encoding="utf-8")

tp = tmp_root / "fincept-qt/scripts/custom/tools/trade_pipeline.py"
tp.write_text(tp.read_text(encoding="utf-8") + "\n# tamper after token creation\n",
              encoding="utf-8")

runner = tmp_root / "fincept-qt/scripts/custom/tools/run_validation.py"
clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
r = subprocess.run(
    [sys.executable, str(runner), "--unlock", str(token),
     "--bind-commit", prov["harness_commit"], "--protocol", "PRE-FNCPT-002",
     "--out", str(tmp_root / "out.json")],
    capture_output=True, text=True, timeout=180, env=clean_env)
check("tampered tree refused exit 2", r.returncode == 2)
check("tamper refusal before consumption, nothing written",
      token.exists() and not (tmp_root / "out.json").exists())
check("dirty-tree refusal reason is explicit",
      "working tree" in r.stdout)

# Committed tamper: clean tree again, but the pin digest is stale.
tp.write_text(tp.read_text(encoding="utf-8") + "\n# tamper committed\n",
              encoding="utf-8")
subprocess.run(["git", "add", "-A"], cwd=tmp_root, check=True, capture_output=True)
subprocess.run(["git", "commit", "-qm", "tamper"], cwd=tmp_root, check=True,
               capture_output=True)
prov2 = compute_provenance(tmp_root, DEFAULT_CRITICAL_FILES, DEFAULT_ENGINE_FILES)
check("committed tamper: clean tree, new commit",
      prov2["working_tree_clean"] and prov2["harness_commit"] != prov["harness_commit"])
token2 = tmp_root / "VALIDATION_UNLOCKED_committed"
token2.write_text(
    f"protocol=PRE-FNCPT-002\ncommit={prov2['harness_commit']}\n"
    f"pin_sha256={pin_digest(prov)}\n", encoding="utf-8")
r2 = subprocess.run(
    [sys.executable, str(runner), "--unlock", str(token2),
     "--bind-commit", prov2["harness_commit"], "--protocol", "PRE-FNCPT-002",
     "--out", str(tmp_root / "out2.json")],
    capture_output=True, text=True, timeout=180, env=clean_env)
check("stale pin hash refused exit 2", r2.returncode == 2)
check("hash refusal reason is explicit", "pin_sha256" in r2.stdout)
check("hash-refused token unconsumed, nothing written",
      token2.exists() and not (tmp_root / "out2.json").exists())

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
