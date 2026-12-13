"""Shared order-block selection for the scanner and the Validator (02B-1b).

One source of truth: no consumer re-implements the strict filter.

    select_obs(snap, last_index, zone_mode="legacy", recent_bars=None)

- legacy: snap["order_blocks"], optionally recency-filtered (scanner use).
- strict: unique 02B-1a identities not invalidated by zone_lifecycle, in the
  legacy order; all zones unless recent_bars is given (Validator use).

FVG zones are NOT handled here: they are unchanged in 02B-1b.
"""

from __future__ import annotations

ZONE_MODES = ("legacy", "strict")


def validate_mode(zone_mode: str) -> str:
    if zone_mode not in ZONE_MODES:
        raise ValueError(f"unknown zone_mode {zone_mode!r}")
    return zone_mode


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def select_obs(snap: dict, last_index: int, zone_mode: str = "legacy",
               recent_bars: int | None = None) -> list:
    """Order blocks kept for `zone_mode`.

    A zone touched but not invalidated stays active (D-1). An invalidated zone
    no longer counts as present.
    """
    validate_mode(zone_mode)
    legacy = list(snap.get("order_blocks", []) or [])
    if zone_mode == "legacy":
        if not recent_bars:
            return legacy
        floor = last_index - max(1, recent_bars)
        return [zone for zone in legacy if int(_get(zone, "created_index", 0)) >= floor]

    lifecycle = snap.get("zone_lifecycle")
    if lifecycle is None:
        raise RuntimeError(
            "zone_mode='strict' requires a 02B-1a engine (zone_lifecycle missing)")
    states = {}
    for row in lifecycle:
        block_row = _get(row, "block", {}) or {}
        raw_origin = _get(block_row, "origin_index", -1)
        key = (str(_get(block_row, "direction", "")),
               -1 if raw_origin is None else int(raw_origin))
        states[key] = _get(row, "state")
    floor = last_index - max(1, recent_bars) if recent_bars else None
    blocks = snap.get("order_blocks_unique")
    if blocks is None:
        # Lifecycle present but no unique list: rebuild identities from legacy.
        blocks = [{"origin_index": _get(zone, "created_index", -1),
                   "direction": _get(zone, "direction", ""),
                   "low": _get(zone, "low"), "high": _get(zone, "high")}
                  for zone in legacy]
    kept = []
    for block in blocks:
        raw_origin = _get(block, "origin_index", -1)
        origin = -1 if raw_origin is None else int(raw_origin)
        if floor is not None and origin < floor:
            continue
        key = (str(_get(block, "direction", "")), origin)
        if key not in states:
            raise ValueError(
                f"strict zone_mode: no lifecycle state for zone {key!r}")
        if states[key] == "invalidated":
            continue
        kept.append(block)
    return kept
