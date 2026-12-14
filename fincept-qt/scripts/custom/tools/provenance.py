#!/usr/bin/env python3
"""Provenance for the NEXT protocol's single read (PRE-FNCPT-002+).

Builds a versioned provenance record for a harness tree: git commit,
SHA-256 of critical harness files and engine files, and a digest over the
canonical record. The decider copies the printed binding lines into the
unlock token (``protocol=`` / ``commit=`` / ``pin_sha256=`` exact lines);
the runner verifies them before consuming the token. PRE-FNCPT-001's
frozen pin is never touched here; this prepares a future protocol only.

CLI (prints the binding lines to paste into the token). With no
--critical/--engine it uses the runner's exact defaults below, so the
printed lines are the ones the runner recomputes:

    python provenance.py --repo . --protocol PRE-FNCPT-002

"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path


DEFAULT_CRITICAL_FILES = [
    "fincept-qt/scripts/custom/tools/run_validation.py",
    "fincept-qt/scripts/custom/tools/path_guard.py",
    "fincept-qt/scripts/custom/tools/provenance.py",
    "fincept-qt/scripts/custom/tools/research_stats.py",
    "fincept-qt/scripts/custom/tools/trade_pipeline.py",
]
DEFAULT_ENGINE_FILES = [
    "fincept-qt/scripts/custom/trading_engines/smc/smc.py",
    "fincept-qt/scripts/custom/trading_engines/smc/smc_lifecycle.py",
]


def _git_commit(repo: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=30)
        return out.stdout.strip() if out.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _working_tree_clean(repo: Path) -> bool:
    try:
        out = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                             capture_output=True, text=True, timeout=30)
        return out.returncode == 0 and not out.stdout.strip()
    except Exception:
        return False


def compute_provenance(repo_root, critical_files, engine_files) -> dict:
    root = Path(repo_root)
    return {
        "harness_commit": _git_commit(root),
        "working_tree_clean": _working_tree_clean(root),
        "files_sha256": {f: _sha(root / f) for f in critical_files},
        "engine_sha256": {f: _sha(root / f) for f in engine_files},
    }


def pin_digest(provenance: dict) -> str:
    canon = json.dumps(provenance, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def binding_lines(provenance: dict, protocol: str) -> list[str]:
    return [
        f"protocol={protocol}",
        f"commit={provenance['harness_commit']}",
        f"pin_sha256={pin_digest(provenance)}",
    ]


def require_provenance_token(token_path, provenance: dict, protocol: str) -> None:
    """Exact-line binding of the token to protocol + commit + pin digest."""
    if provenance.get("harness_commit") == "unknown":
        raise PermissionError(
            "validation locked: harness commit unknown, provenance cannot bind")
    if not provenance.get("working_tree_clean", False):
        raise PermissionError(
            "validation locked: working tree dirty, provenance cannot bind")
    lines = {ln.strip() for ln in
             Path(token_path).read_text(encoding="utf-8", errors="ignore").splitlines()}
    for line in binding_lines(provenance, protocol):
        if line not in lines:
            raise PermissionError(
                f"validation locked: unlock token missing binding line {line!r}")


def _selftest() -> int:
    failures = 0

    def check(name, ok):
        nonlocal failures
        print(("PASS " if ok else "FAIL ") + name)
        failures += 0 if ok else 1

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "engine.py").write_text("ENGINE = 1\n", encoding="utf-8")
        (root / "harness.py").write_text("HARNESS = 2\n", encoding="utf-8")
        prov_unknown = compute_provenance(root, ["harness.py"], ["engine.py"])
        check("non-git tree commit is unknown",
              prov_unknown["harness_commit"] == "unknown")
        bad_token = root / "VALIDATION_UNLOCKED_bad"
        bad_token.write_text(
            "\n".join(binding_lines(prov_unknown, "PRE-FNCPT-002")) + "\n",
            encoding="utf-8")
        try:
            require_provenance_token(bad_token, prov_unknown, "PRE-FNCPT-002")
            check("unknown commit refused", False)
        except PermissionError:
            check("unknown commit refused", True)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=root, check=True)
        prov = compute_provenance(root, ["harness.py"], ["engine.py"])
        check("commit recorded from git tree",
              prov["harness_commit"] != "unknown")
        check("file hashes recorded",
              set(prov["files_sha256"]) == {"harness.py"}
              and set(prov["engine_sha256"]) == {"engine.py"})
        digest = pin_digest(prov)
        check("digest stable for same record", digest == pin_digest(prov))
        token = root / "VALIDATION_UNLOCKED_test"
        token.write_text("\n".join(binding_lines(prov, "PRE-FNCPT-002")) + "\n",
                         encoding="utf-8")
        try:
            require_provenance_token(token, prov, "PRE-FNCPT-002")
            check("bound token accepted", True)
        except PermissionError:
            check("bound token accepted", False)
        (root / "harness.py").write_text("HARNESS = 3\n", encoding="utf-8")
        tampered = compute_provenance(root, ["harness.py"], ["engine.py"])
        try:
            require_provenance_token(token, tampered, "PRE-FNCPT-002")
            check("tampered tree digest refused", False)
        except PermissionError:
            check("tampered tree digest refused", True)
        try:
            require_provenance_token(token, prov, "PRE-FNCPT-003")
            check("wrong protocol refused", False)
        except PermissionError:
            check("wrong protocol refused", True)
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--protocol", required=False)
    parser.add_argument("--critical", nargs="+", default=None)
    parser.add_argument("--engine", nargs="*", default=None)
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if not args.protocol:
        parser.error("--protocol is required (or use --selftest); "
                     "--critical/--engine default to the runner lists")
    prov = compute_provenance(args.repo, args.critical or DEFAULT_CRITICAL_FILES,
                              DEFAULT_ENGINE_FILES if args.engine is None
                              else args.engine)
    if prov["harness_commit"] == "unknown":
        print("error: harness commit unknown (not a git tree); refusing to bind",
              file=sys.stderr)
        return 2
    for line in binding_lines(prov, args.protocol):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
