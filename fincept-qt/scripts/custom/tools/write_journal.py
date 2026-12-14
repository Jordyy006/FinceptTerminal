#!/usr/bin/env python3
"""Generate SMC_02B_JOURNAL.md from the pin and the environment.

The section 13 journal is never typed by hand: every field comes from
HARNESS_PIN.json or the runtime, and the fields that only exist after the
single validation read are explicit PENDING placeholders.
"""

from __future__ import annotations

import json
import platform
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from path_guard import refuse_frozen

FIELDS = ("harness_commit", "harness_files_sha256", "engine_commit", "engine_files",
          "data_manifest_sha256", "freeze_manifest_sha256", "seed", "declared_tests",
          "alpha_family", "alpha_per_test", "block_resamples", "python", "os",
          "independent_review", "raw_output", "final_status")


def build(pin_path, out_path, *, read_utc="NOT READ", validation_sha256="NOT READ",
          independent_review="PENDING", raw_output="PENDING",
          final_status="PENDING") -> Path:
    pin = json.loads(Path(pin_path).read_text(encoding="utf-8"))
    convention = pin["convention"]
    values = {
        "harness_commit": pin["harness_commit"],
        "harness_files_sha256": json.dumps(pin["harness_files_sha256"], sort_keys=True),
        "engine_commit": pin["engine_commit"],
        "engine_files": json.dumps(pin["engine_files"], sort_keys=True),
        "data_manifest_sha256": pin["data_manifest_sha256"],
        "freeze_manifest_sha256": pin["freeze_manifest_sha256"],
        "seed": convention["seed"],
        "declared_tests": convention["declared_tests"],
        "alpha_family": convention["family_alpha"],
        "alpha_per_test": convention["alpha_per_test"],
        "block_resamples": f'{convention["block"]} / {convention["resamples"]}',
        "python": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "independent_review": independent_review,
        "raw_output": raw_output,
        "final_status": final_status,
    }
    lines = ["# SMC-02B measurement journal (section 13)", "",
             f"- generated_utc: {datetime.now(timezone.utc).isoformat()}",
             f"- read_utc: {read_utc}",
             f"- validation_slice_sha256: {validation_sha256}"]
    lines += [f"- {key}: {values[key]}" for key in FIELDS]
    out_path = refuse_frozen(out_path)
    Path(out_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return Path(out_path)


def _selftest() -> int:
    failures = 0
    import tempfile as _tf
    _tmp = Path(_tf.mkdtemp(prefix="journal_pin_"))
    _pin_data = {
        "harness_commit": "0" * 40,
        "harness_files_sha256": {},
        "engine_commit": "1" * 40,
        "engine_files": {},
        "data_manifest_sha256": "x",
        "freeze_manifest_sha256": "y",
        "convention": {"seed": 20261212, "declared_tests": 2,
                       "family_alpha": 0.05, "alpha_per_test": 0.025,
                       "block": 20, "resamples": 10000},
    }
    pin = _tmp / "HARNESS_PIN.json"
    pin.write_text(json.dumps(_pin_data), encoding="utf-8")
    out = Path(tempfile.gettempdir()) / "journal_selftest.md"
    text = build(pin, out).read_text(encoding="utf-8")
    missing = [field for field in FIELDS if field not in text]
    if missing:
        print(f"FAIL missing {missing}")
        failures += 1
    else:
        print("PASS the generated journal has every field")
    if "PENDING" not in text:
        print("FAIL unread fields are not marked PENDING")
        failures += 1
    else:
        print("PASS unread fields are PENDING")
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())
