"""Global Market Intelligence + West Africa aggregator.

Both providers are standalone scripts; their directories are added to
sys.path so this module works no matter which directory Python was launched
from (PythonRunner uses scripts/ as the working directory).
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]  # scripts/custom
for _sub in ("data_providers/brvm", "data_providers/gdelt"):
    _p = str(_ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from brvm_provider import get as brvm_get  # noqa: E402
from gdelt_provider import search as gdelt_search  # noqa: E402


def global_intel(query: str = "central bank") -> dict:
    return {"gdelt": gdelt_search(query)}


def west_africa() -> dict:
    return {"equities": brvm_get("equities"), "macro": brvm_get("macro")}
