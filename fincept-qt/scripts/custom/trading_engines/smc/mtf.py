"""Multi-timeframe confluence analyzer.

Combines per-timeframe SMC snapshots into explicit CONTEXT / SETUP / EXECUTION
verdicts plus one overall verdict. Timeframes are ordered explicitly - sorting
by string length would rank "H1" below "M15".

Temporal contract
    * MT5 Python timestamps are UTC (never shift them by the broker offset).
    * `as_of` is the single UTC decision instant. Every timeframe contributes
      only candles whose close time is <= as_of, so a forming bar can never
      confirm anything.
    * The last closed candle of H4/H1/M15/M5/M1 naturally has different
      timestamps. That is not an error: each age is reported and only
      genuinely stale data is flagged.

Divergence contract
    A lower timeframe moving against the dominant bias is NOT automatically an
    invalidation:
      correction      counter-move without breaking the protected level
      contradiction   confirmed counter CHoCH AND close beyond that level
      invalidation    H4 structure flipped, or an explicit scenario condition
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Sequence

from smc import Candle, analyze, parse_timestamp, session_of

TIMEFRAME_RANK = {
    "M1": 1, "M5": 2, "M15": 3, "M30": 4,
    "H1": 5, "H4": 6, "D1": 7, "W1": 8, "MN": 9,
}

TIMEFRAME_MINUTES = {
    "M1": 1, "M5": 5, "M15": 15, "M30": 30,
    "H1": 60, "H4": 240, "D1": 1440, "W1": 10080, "MN": 43200,
}

HIERARCHY = ("H4", "H1", "M15", "M5", "M1")

ROLES = {
    "H4": "context",
    "H1": "intermediate",
    "M15": "setup",
    "M5": "confirmation",
    "M1": "trigger",
}


def timeframe_rank(tf: str) -> tuple[int, str]:
    return (TIMEFRAME_RANK.get(tf.upper(), 99), tf.upper())


def timeframe_minutes(tf: str) -> int:
    return TIMEFRAME_MINUTES.get(tf.upper(), 0)


def as_utc(value) -> datetime:
    """None -> now; datetime -> UTC aware; str -> ISO UTC."""
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return parse_timestamp(str(value))


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def candle_close_time(candle: Candle, timeframe: str | None = None) -> datetime:
    minutes = timeframe_minutes(timeframe or candle.timeframe)
    opened = parse_timestamp(candle.timestamp)
    return opened + timedelta(minutes=minutes)


def drop_unclosed(candles: Sequence[Candle], as_of=None, timeframe: str | None = None) -> list[Candle]:
    """Keep only candles fully closed at `as_of` (UTC)."""
    cut = as_utc(as_of)
    return [c for c in candles if candle_close_time(c, timeframe) <= cut]


def stale_after_seconds(timeframe: str, factor: float = 2.0) -> float:
    return max(60.0, timeframe_minutes(timeframe) * 60.0 * factor)


def align_timeframes(candles_by_tf: dict, as_of=None, stale_factor: float = 2.0) -> dict:
    """Same decision instant for every timeframe, without equalizing timestamps."""
    cut = as_utc(as_of)
    by_tf: dict[str, list[Candle]] = {}
    meta: dict[str, dict] = {}
    for tf, candles in candles_by_tf.items():
        rows = list(candles or [])
        closed = drop_unclosed(rows, cut, tf)
        by_tf[tf] = closed
        last = closed[-1] if closed else None
        close_time = candle_close_time(last, tf) if last else None
        age = (cut - close_time).total_seconds() if close_time else None
        meta[tf] = {
            "count": len(closed),
            "dropped_unclosed": len(rows) - len(closed),
            "last_closed": last.timestamp if last else None,
            "last_close_time": _iso(close_time),
            "age_seconds": age,
            "stale": age is not None and age > stale_after_seconds(tf, stale_factor),
        }
    return {"as_of": _iso(cut), "by_tf": by_tf, "meta": meta}


def bias_from_structure(snap: dict) -> str:
    """Derive a directional bias from the latest structure event."""
    events = snap.get("structure", [])
    if not events:
        return "neutral"
    last = events[-1]
    return "bullish" if last.direction == "bullish" else "bearish"


def _event_dict(event) -> dict:
    return {"kind": event.kind, "direction": event.direction,
            "index": event.index, "level": event.level}


def _zone_rows(zones) -> list[dict]:
    active = [z for z in zones if not z.mitigated and not z.invalidated]
    return [{"kind": z.kind, "direction": z.direction, "low": z.low, "high": z.high,
             "created_index": z.created_index} for z in active[-3:]]


def _report(snap: dict, candles: Sequence[Candle], tf: str, meta: dict, category: str,
            spec: dict | None) -> dict:
    last_event = snap["structure"][-1] if snap["structure"] else None
    active_ob = [z for z in snap["order_blocks"] if not z.mitigated and not z.invalidated]
    active_fvg = [z for z in snap["fvgs"] if not z.mitigated and not z.invalidated]
    pd = snap["premium_discount"]
    price = candles[-1].close
    equilibrium = float(pd.get("equilibrium") or 0.0)
    if equilibrium and price > equilibrium:
        pd_zone = "premium"
    elif equilibrium and price < equilibrium:
        pd_zone = "discount"
    else:
        pd_zone = "equilibrium"

    report = {
        "timeframe": tf,
        "role": ROLES.get(tf, ""),
        "bias": bias_from_structure(snap),
        "session": session_of(candles[-1].timestamp, category),
        "price": price,
        "last_event": _event_dict(last_event) if last_event else None,
        "structure": [f"{e.kind} {e.direction}" for e in snap["structure"][-5:]],
        "zones": {
            "order_blocks": len(active_ob),
            "fvgs": len(active_fvg),
            "active_order_blocks": _zone_rows(active_ob),
            "active_fvgs": _zone_rows(active_fvg),
        },
        "events": {
            "displacement": len(snap["displacement"]),
            "last_displacement": snap["displacement"][-1] if snap["displacement"] else None,
            "swept_high": snap["liquidity"]["swept_high"],
            "swept_low": snap["liquidity"]["swept_low"],
            "equal_highs": len(snap["liquidity"]["equal_highs"]),
            "equal_lows": len(snap["liquidity"]["equal_lows"]),
        },
        "premium_discount": {"equilibrium": equilibrium, "zone": pd_zone},
        # Legacy keys kept for existing consumers.
        "displacement": bool(snap["displacement"]),
        "liquidity": {
            "swept_high": snap["liquidity"]["swept_high"],
            "swept_low": snap["liquidity"]["swept_low"],
            "equal_highs": len(snap["liquidity"]["equal_highs"]),
            "equal_lows": len(snap["liquidity"]["equal_lows"]),
        },
        **meta,
    }

    if spec:
        from validator import _check  # local import: validator imports mtf
        status, reasons, blockers = _check(candles, snap, spec, tf)
        report.update({"status": status, "reasons": reasons, "blockers": blockers})
    else:
        report["status"] = "VALID" if last_event else "CAUTION"
        report["reasons"] = []
        report["blockers"] = []
    return report


def per_timeframe_report(candles_by_tf: dict, as_of=None, category: str = "fx",
                         spec: dict | None = None, stale_factor: float = 2.0) -> dict:
    aligned = align_timeframes(candles_by_tf, as_of, stale_factor)
    reports: dict[str, dict] = {}
    snaps: dict[str, dict] = {}
    for tf, candles in aligned["by_tf"].items():
        meta = aligned["meta"][tf]
        if not candles:
            reports[tf] = {"timeframe": tf, "role": ROLES.get(tf, ""), "bias": "neutral",
                           "error": "no closed candles", **meta}
            continue
        snap = analyze(candles)
        snaps[tf] = snap
        reports[tf] = _report(snap, candles, tf, meta, category, spec)
    return {"as_of": aligned["as_of"], "timeframes": reports, "snaps": snaps,
            "meta": aligned["meta"]}


def _protected_level(swings, bias: str) -> float | None:
    if bias == "bearish":
        highs = [s.price for s in swings if s.kind in ("HH", "LH")]
        return highs[-1] if highs else None
    if bias == "bullish":
        lows = [s.price for s in swings if s.kind in ("HL", "LL")]
        return lows[-1] if lows else None
    return None


def confluence(candles_by_tf: dict, as_of=None, category: str = "fx", spec: dict | None = None,
               stale_factor: float = 2.0) -> dict:
    """Hierarchical confluence with correction / contradiction / invalidation."""
    detailed = per_timeframe_report(candles_by_tf, as_of, category, spec, stale_factor)
    reports = detailed["timeframes"]
    snaps = detailed["snaps"]

    available = [tf for tf in HIERARCHY if tf in reports and reports[tf].get("count")]
    missing = [tf for tf in HIERARCHY if tf not in available]
    biases = {tf: reports[tf]["bias"] for tf in available}

    context_bias = biases.get("H4", "neutral")
    if context_bias == "neutral" and available:
        # No H4 yet: fall back to the highest timeframe present, but say so.
        context_bias = biases[available[0]]

    lowest = sorted(available, key=timeframe_rank)[0] if available else None
    price = reports[lowest]["price"] if lowest else None

    protected = _protected_level(snaps["H4"]["swings"], context_bias) if "H4" in snaps else None
    broke_protected = False
    if protected is not None and price is not None:
        broke_protected = price > protected if context_bias == "bearish" else price < protected

    divergences = []
    for tf in available:
        bias = biases[tf]
        if context_bias not in ("bullish", "bearish") or bias in (context_bias, "neutral"):
            continue
        last = reports[tf].get("last_event") or {}
        counter_choch = last.get("kind") == "CHOCH" and last.get("direction") == bias
        if tf == "H4":
            kind, why = "invalidation", "H4 structure itself flipped"
        elif broke_protected and counter_choch and tf in ("H1", "M15"):
            # A confirmed intermediate CHoCH beyond the protected level is a
            # structural contradiction, not just a price incursion.
            kind, why = "contradiction", f"{tf} CHoCH {bias} confirmed beyond the protected H4 level"
        elif broke_protected:
            # LEVEL_BREACH: price went through the level, structure did not
            # confirm it. Never enough to declare a trend change.
            kind, why = "level_breach", f"{tf} closed beyond the protected H4 level without confirming structure"
        elif counter_choch:
            kind, why = "correction", f"{tf} CHoCH {bias} without breaking the protected level"
        else:
            kind, why = "correction", f"{tf} is {bias} while H4 is {context_bias}"
        divergences.append({"timeframe": tf, "bias": bias, "context_bias": context_bias,
                            "kind": kind, "reason": why})

    contradictions = [d for d in divergences if d["kind"] == "contradiction"]
    level_breaches = [d for d in divergences if d["kind"] == "level_breach"]
    invalidations = [d for d in divergences if d["kind"] == "invalidation"]

    h4_event = reports.get("H4", {}).get("last_event") or {}
    h4_status = reports.get("H4", {}).get("status")
    htf_invalidation = None
    if h4_status == "REJECT":
        htf_invalidation = {"timeframe": "H4", "kind": "HTF_INVALIDATION",
                            "reason": "H4 validator rejected the scenario"}
    elif h4_event.get("kind") == "CHOCH" and contradictions:
        htf_invalidation = {"timeframe": "H4", "kind": "HTF_INVALIDATION",
                            "reason": "H4 CHoCH plus a confirmed intermediate contradiction"}

    level_breach = None
    if broke_protected:
        level_breach = {"timeframe": lowest, "price": price, "protected_level": protected,
                        "direction": context_bias,
                        "confirmed_structure": bool(contradictions),
                        "breached_by": [d["timeframe"] for d in level_breaches]}

    # ---- Context ----
    context_reasons, context_blockers = [], []
    h4 = reports.get("H4", {})
    if "H4" not in available:
        context_status = "CAUTION"
        context_reasons.append("H4 missing")
    elif h4.get("stale"):
        context_status = "CAUTION"
        context_reasons.append("H4 data is stale")
    elif h4.get("status") == "REJECT":
        context_status = "REJECT"
        context_blockers.append("H4 validator rejected the scenario")
    elif context_bias == "neutral":
        context_status = "CAUTION"
        context_reasons.append("no dominant H4 bias")
    else:
        context_status = "VALID"
        context_reasons.append(f"H4 bias {context_bias}")
    if (h4.get("last_event") or {}).get("kind") == "CHOCH":
        context_reasons.append("H4 just printed a CHoCH - fresh context, not yet dominant")
        if context_status == "VALID":
            context_status = "CAUTION"

    # ---- Intermediate (H1): validates the context, never an automatic veto ----
    intermediate_status = "CAUTION"
    intermediate_reasons = []
    if "H1" not in available:
        intermediate_reasons.append("H1 missing")
    elif reports["H1"].get("stale"):
        intermediate_reasons.append("H1 data is stale")
    elif any(d["timeframe"] == "H1" and d["kind"] == "contradiction" for d in divergences):
        intermediate_status = "REJECT"
        intermediate_reasons.append("H1 contradicts the H4 structure beyond the protected level")
    elif biases["H1"] == context_bias and context_bias != "neutral":
        intermediate_status = "VALID"
        intermediate_reasons.append(f"H1 confirms H4 ({context_bias})")
    else:
        intermediate_reasons.append(f"H1 {biases['H1']} vs H4 {context_bias} - correction, no veto")

    # ---- Setup ----
    setup_status = "CAUTION"
    setup_reasons, setup_blockers = [], []
    m15 = reports.get("M15", {})
    if "M15" not in available:
        setup_reasons.append("M15 missing")
    elif m15.get("stale"):
        setup_reasons.append("M15 data is stale")
    elif m15.get("status") == "REJECT":
        setup_status = "REJECT"
        setup_blockers.append("M15 validator rejected the setup")
    elif biases["M15"] == context_bias and context_bias != "neutral":
        setup_status = "VALID"
        setup_reasons.append(f"M15 setup aligned with H4 ({context_bias})")
    elif any(d["timeframe"] == "M15" and d["kind"] == "contradiction" for d in divergences):
        setup_status = "REJECT"
        setup_blockers.append("M15 contradicts H4 beyond the protected level")
    else:
        setup_reasons.append(f"M15 {biases['M15']} vs H4 {context_bias} (pullback or correction)")

    # ---- Execution ----
    execution_status = "CAUTION"
    execution_reasons, execution_blockers = [], []
    m5 = reports.get("M5", {})
    m1 = reports.get("M1", {})
    if "M5" not in available or "M1" not in available:
        execution_reasons.append("M5/M1 missing")
    elif m1.get("stale") or m5.get("stale"):
        execution_reasons.append("M5/M1 data is stale")
    elif any(d["timeframe"] in ("M5", "M1") and d["kind"] == "contradiction" for d in divergences):
        execution_status = "REJECT"
        execution_blockers.append("M5/M1 invalidated the setup structurally")
    else:
        trigger = bool(m1.get("last_event")) or m1.get("events", {}).get("displacement", 0) > 0 \
            or m1.get("events", {}).get("swept_high") or m1.get("events", {}).get("swept_low")
        aligned = biases.get("M5") == biases.get("M1")
        if aligned and trigger and biases.get("M1") not in ("neutral",) \
                and biases.get("M1") == context_bias:
            execution_status = "VALID"
            execution_reasons.append(f"M5/M1 aligned {biases['M1']} with a trigger")
        elif aligned and trigger:
            execution_reasons.append(f"M5/M1 agree {biases['M1']} but against H4 - countertrend trigger")
        elif any(d["timeframe"] == "M1" for d in divergences):
            execution_reasons.append("M1 is a correction, not a rejection")
        else:
            execution_reasons.append("trigger not confirmed")

    # ---- Overall ----
    blockers = [d["reason"] for d in divergences if d["kind"] in ("contradiction", "invalidation")]
    blockers += context_blockers + setup_blockers + execution_blockers
    if htf_invalidation:
        blockers.append(htf_invalidation["reason"])
    if invalidations or contradictions or htf_invalidation or \
            "REJECT" in (context_status, intermediate_status, setup_status, execution_status):
        overall = "REJECT"
    elif missing or level_breaches:
        # A level breach is not a trend change; it is a caution.
        overall = "CAUTION"
    elif context_status == intermediate_status == setup_status == execution_status == "VALID":
        overall = "VALID"
    else:
        overall = "CAUTION"

    confirm_tf = lowest or "none"
    aligned_count = sum(1 for tf in available if biases[tf] == context_bias)
    return {
        "as_of": detailed["as_of"],
        "bias": context_bias,
        "confirm_timeframe": confirm_tf,
        "confirm_bias": biases.get(confirm_tf, "neutral"),
        "alignment": (aligned_count / len(available)) if available else 0.0,
        "timeframes": reports,
        "verdict": overall,
        "context": {"status": context_status, "bias": context_bias,
                    "reasons": context_reasons, "blockers": context_blockers},
        "intermediate": {"status": intermediate_status, "bias": biases.get("H1", "neutral"),
                         "reasons": intermediate_reasons, "blockers": []},
        "setup": {"status": setup_status, "bias": biases.get("M15", "neutral"),
                  "reasons": setup_reasons, "blockers": setup_blockers},
        "execution": {"status": execution_status, "bias": biases.get("M1", "neutral"),
                      "reasons": execution_reasons, "blockers": execution_blockers},
        "divergences": divergences,
        "corrections": [d for d in divergences if d["kind"] == "correction"],
        "contradictions": contradictions,
        "invalidations": invalidations,
        "structure_events": {
            "level_breach": level_breach,
            "structure_contradiction": contradictions,
            "htf_invalidation": htf_invalidation,
        },
        "missing": missing,
        "protected_level": protected,
        "broke_protected": broke_protected,
        "price": price,
        "reasons": context_reasons + setup_reasons + execution_reasons,
        "blockers": blockers,
    }


def analyze_mtf(candles_by_tf: dict, as_of=None, category: str = "fx",
                spec: dict | None = None) -> dict:
    """Analyze several timeframes at one UTC instant.

    `candles_by_tf` maps timeframe label -> candle list (e.g. {"H4": [...], ...}).
    Kept under its historical name; the hierarchy lives in `confluence()`.
    """
    if not candles_by_tf:
        return {"bias": "neutral", "confirm": "none", "confirm_timeframe": "none",
                "confirm_bias": "neutral", "timeframes": {}, "verdict": "REJECT", "alignment": 0.0,
                "context": {"status": "CAUTION", "reasons": ["no data"]},
                "setup": {"status": "CAUTION", "reasons": ["no data"]},
                "execution": {"status": "CAUTION", "reasons": ["no data"]},
                "divergences": [], "corrections": [], "contradictions": [],
                "invalidations": [], "missing": list(HIERARCHY),
                "reasons": ["no data"], "blockers": ["no data"]}
    return confluence(candles_by_tf, as_of=as_of, category=category, spec=spec)
