#!/usr/bin/env python3
"""The only sanctioned entry to the validation slice.

It refuses to open the file unless the unlock token exists: the discipline is
enforced by code, not by intention.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from path_guard import require_validation_unlock


# NOTE: existence-only legacy gate unless protocol/commit are passed;
# not equivalent to the runner binding+consume path. Do not use as an
# alternative authorization route for validation reads.
def read_validation(path, unlock_path="VALIDATION_UNLOCKED", protocol=None,
                    commit=None) -> str:
    require_validation_unlock(unlock_path, protocol=protocol,
                            commit=commit)  # before any open()
    return Path(path).read_text(encoding="utf-8")


def _selftest() -> int:
    failures = 0
    data = Path(tempfile.gettempdir()) / "validation_slice_test.txt"
    data.write_text("slice", encoding="utf-8")
    token = Path(tempfile.gettempdir()) / "VALIDATION_UNLOCKED_test"
    try:
        try:
            read_validation(data, token)
            print("FAIL locked read accepted"); failures += 1
        except PermissionError:
            print("PASS locked read refused")
        token.write_text("go", encoding="utf-8")
        try:
            content = read_validation(data, token)
            if content == "slice":
                print("PASS unlocked read accepted")
            else:
                print("FAIL wrong content"); failures += 1
        finally:
            token.unlink()
    finally:
        data.unlink()
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())
