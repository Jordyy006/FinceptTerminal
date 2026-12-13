#!/usr/bin/env python3
"""Freeze manifest for PRE-FNCPT-001: SHA-256 of the protocol and its inputs.

Usage:
    python freeze_protocol.py PRE-FNCPT-001.md PRE-FNCPT-001_F2B_RESULTS.md

The manifest is written next to the first file. It is NOT a freeze by itself:
the decider must sign section 14 and commit the manifest with the protocol.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from path_guard import refuse_frozen


def main(argv: list[str]) -> int:
    if not argv:
        raise SystemExit("give at least the protocol document")
    manifest = {
        "generated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "status": "NOT FROZEN - requires the decider's signature (section 14) and a dated commit",
        "rule": "sha256 of the file bytes",
        "files": {},
    }
    for text in argv:
        path = Path(text)
        manifest["files"][path.name] = {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size,
            "path": str(path),
        }
    out = Path(argv[0]).with_name("PRE-FNCPT-001_FREEZE_MANIFEST.json")
    try:
        out = refuse_frozen(out)
    except PermissionError as exc:
        print(exc)
        print("pass an explicit output outside the frozen directory")
        return 2
    out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
