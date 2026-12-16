"""VALID / CAUTION / REJECT setup validator.

Consumes the output of smc.analyze() plus a strategy definition and returns a
status with the exact conditions that justify it — never an opaque score.

Semantics:
    VALID    every required condition is confirmed and nothing invalidates it
    CAUTION  a required condition is missing, but nothing invalidates the setup
    REJECT   an invalidating condition is present (or no data at all)

Strategy definition (dict):
    {
      "name": "liquidity_sweep",
      "require": {
        "structure": ["CHOCH"],        # any of these structure kinds
        "sweep": true,                 # require a liquidity sweep
        "displacement": true,          # require an impulsive candle
        "zone": "order_block",         # "order_block" | "fvg" | null
        "session": ["london", "newyork"]
      },
      "invalidate": {
        "structure": ["BOS"]           # opposite BOS invalidates
      }
    }
"""

from __future__ import annotations

from typing import Sequence

from zone_select import select_obs, validate_mode

VALID = "VALID"
CAUTION = "CAUTION"
REJECT = "REJECT"

_RANK = {VALID: 2, CAUTION: 1, REJECT: 0}

DISCLAIMER = ("SMC verdicts are rule-based heuristics — VALID means rule "
              "coherence only, never a signal. aucun avantage statistique "
              "démontré (validation PRE-FNCPT-001 : NO_EDGE).")


def _check(candles, snap: dict, spec: dict, timeframe: str,
          zone_mode: str = "legacy") -> tuple[str, list[str], list[str]]:
    """Return (status, reasons, blockers) for one timeframe.

    `blockers` only contains hard invalidations. Missing requirements are
    reported through `reasons` and downgrade the status to CAUTION.
    """
    validate_mode(zone_mode)
    reasons: list[str] = []
    blockers: list[str] = []
    missing: list[str] = []
    req = spec.get("require", {})
    inv = spec.get("invalidate", {})

    structure_kinds = [e.kind for e in snap.get("structure", [])]
    if req.get("structure"):
        if not any(k in structure_kinds for k in req["structure"]):
            missing.append(f"structure {req['structure']} absent (found {structure_kinds or 'none'})")
        else:
            reasons.append(f"structure {req['structure']} present")

    if req.get("sweep"):
        liq = snap.get("liquidity", {})
        if not (liq.get("swept_high") or liq.get("swept_low")):
            missing.append("no liquidity sweep")
        else:
            reasons.append("liquidity swept")

    if req.get("displacement"):
        if not snap.get("displacement"):
            missing.append("no displacement candle")
        else:
            reasons.append("displacement present")

    zone_kind = req.get("zone")
    if zone_kind:
        # Order blocks follow the shared 02B-1b selection (all zones, no
        # recency); FVG zones are unchanged in 02B-1b.
        if zone_kind == "order_block":
            present = bool(select_obs(snap, len(candles) - 1, zone_mode))
        else:
            present = bool(snap.get("fvgs"))
        if not present:
            missing.append(f"no {zone_kind} zone")
        else:
            reasons.append(f"{zone_kind} zone present")

    if req.get("session"):
        if snap.get("session") not in req["session"]:
            missing.append(f"session {snap.get('session')} not in {req['session']}")
        else:
            reasons.append(f"session {snap.get('session')} ok")

    if inv.get("structure"):
        bad = [k for k in inv["structure"] if k in structure_kinds]
        if bad:
            blockers.append(f"invalidating structure {bad}")

    if blockers:
        return REJECT, reasons, blockers
    if missing:
        return CAUTION, reasons + missing, blockers
    return VALID, reasons, blockers


def validate(candles_by_tf: dict[str, Sequence], snap_by_tf: dict[str, dict], spec: dict,
             zone_mode: str = "legacy") -> dict:
    """Validate a setup across timeframes.

    `candles_by_tf` / `snap_by_tf` map timeframe -> candles / analyze() output.
    The lowest timeframe present is the confirmation timeframe.
    """
    validate_mode(zone_mode)
    if not snap_by_tf:
        return {"status": REJECT, "reasons": [], "blockers": ["no data"], "timeframes": {}, "disclaimer": DISCLAIMER}

    from mtf import timeframe_rank

    tf_order = sorted(snap_by_tf.keys(), key=timeframe_rank)
    confirm_tf = tf_order[0]
    per_tf = {}
    worst = VALID
    for tf in tf_order:
        status, reasons, blockers = _check(candles_by_tf.get(tf, []), snap_by_tf[tf], spec, tf, zone_mode)
        per_tf[tf] = {"status": status, "reasons": reasons, "blockers": blockers}
        if _RANK[status] < _RANK[worst]:
            worst = status

    return {
        "status": worst,
        "confirm_timeframe": confirm_tf,
        "timeframes": per_tf,
        "reasons": per_tf[confirm_tf]["reasons"],
        "blockers": per_tf[confirm_tf]["blockers"],
        "disclaimer": DISCLAIMER,
    }


ROLE_TIMEFRAMES = {
    "context": "H4",
    "intermediate": "H1",
    "setup": "M15",
    "confirmation": "M5",
    "trigger": "M1",
}


def validate_roles(candles_by_tf: dict[str, Sequence], snap_by_tf: dict[str, dict],
                   spec: dict, roles: dict[str, str] | None = None,
                   zone_mode: str = "legacy") -> dict:
    """Hierarchical view of the same rules: one status per role.

    Unlike validate(), a missing timeframe is an explicit CAUTION for its role
    instead of being silently absent, and the result keeps the role mapping so
    the confluence engine can distinguish a context problem from a trigger one.
    """
    validate_mode(zone_mode)
    roles = roles or ROLE_TIMEFRAMES
    validate_mode(zone_mode)
    per_role: dict[str, dict] = {}
    missing: list[str] = []
    for role, tf in roles.items():
        if tf not in snap_by_tf:
            per_role[role] = {"timeframe": tf, "status": CAUTION,
                              "reasons": [f"{tf} missing"], "blockers": []}
            missing.append(tf)
            continue
        status, reasons, blockers = _check(candles_by_tf.get(tf, []), snap_by_tf[tf], spec, tf, zone_mode)
        per_role[role] = {"timeframe": tf, "status": status,
                          "reasons": reasons, "blockers": blockers}

    statuses = [entry["status"] for entry in per_role.values()]
    worst = min(statuses, key=lambda status: _RANK[status]) if statuses else REJECT
    return {"status": worst, "roles": per_role, "missing": missing,
            "disclaimer": DISCLAIMER}
