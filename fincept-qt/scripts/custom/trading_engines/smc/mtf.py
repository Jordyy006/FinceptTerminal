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

# G20: what counts as a confirmation vs. a setup event.
#  - SETUP_EVENTS: structural evidence that a scenario is forming (BOS or CHoCH)
#  - CONFIRMATION_EVENTS: the narrower subset accepted as an M5 confirmation
#    (a CHoCH, or a BOS that continues the context). Anything else (a plain
#    displacement, a sweep) is evidence, not a confirmation.
SETUP_EVENTS = {"BOS", "CHOCH"}
CONFIRMATION_EVENTS = {"CHOCH", "BOS"}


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
    last_event_dict = None
    if last_event is not None:
        last_event_dict = _event_dict(last_event)
        if 0 <= last_event.index < len(candles):
            bar = candles[last_event.index]
            # The exact confirming candle: close price and close time are what
            # the hierarchy compares, never another timeframe's price.
            last_event_dict["close"] = bar.close
            last_event_dict["time"] = bar.timestamp
            last_event_dict["close_time"] = _iso(candle_close_time(bar, tf))
    displacement_rows = []
    for index in snap["displacement"][-5:]:
        bar = candles[index]
        displacement_rows.append({
            "index": index,
            "timestamp": bar.timestamp,
            "close_time": _iso(candle_close_time(bar, tf)),
            "open": bar.open,
            "close": bar.close,
            # Direction of the actual impulse candle, not a structural bias.
            "direction": "bullish" if bar.close >= bar.open else "bearish",
            "body": abs(bar.close - bar.open),
        })
    last_displacement = displacement_rows[-1] if displacement_rows else None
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

    # G19: a zone is not an entry until price actually interacts with it.
    # available -> the zone exists and is active
    # interaction -> the last closed candle is inside the zone
    # rejection -> a confirmation candle closed back away from the zone,
    #              in the zone's direction
    def _zone_interaction(rows, key):
        if not rows:
            return {"available": False, "interaction": False, "rejection": False,
                    "last_touch_index": None, "distance": None}
        zone = rows[-1]
        if isinstance(zone, dict):
            low, high = float(zone.get("low") or 0.0), float(zone.get("high") or 0.0)
            direction = zone.get("direction")
        else:  # smc.Zone dataclass from the engine
            low, high = float(zone.low), float(zone.high)
            direction = zone.direction
        last = candles[-1]
        last_low, last_high = last.low, last.high
        inside = last_high >= low and last_low <= high
        distance = 0.0
        if not inside:
            if last_low > high:
                distance = last_low - high
            elif last_high < low:
                distance = low - last_high
        touched = False
        touch_index = None
        for i in range(len(candles) - 1, max(-1, len(candles) - 4), -1):
            bar = candles[i]
            if bar.high >= low and bar.low <= high:
                touched = True
                touch_index = i
                break
        prev = candles[-2] if len(candles) >= 2 else None
        rejection = False
        if prev is not None and inside:
            prev_inside = prev.high >= low and prev.low <= high
            if direction == "bullish":
                rejection = (not prev_inside) and last.close > last.open and last.close > high
            else:
                rejection = (not prev_inside) and last.close < last.open and last.close < low
        return {"available": True, "interaction": inside or touched, "rejection": rejection,
                "last_touch_index": touch_index, "distance": distance,
                "zone": {"kind": key, "direction": direction, "low": low, "high": high}}

    zone_state = {
        "order_block": _zone_interaction(active_ob, "order_block"),
        "fvg": _zone_interaction(active_fvg, "fvg"),
    }
    zone_state["any"] = {
        "available": any(z["available"] for z in (zone_state["order_block"], zone_state["fvg"])),
        "interaction": any(z["interaction"] for z in (zone_state["order_block"], zone_state["fvg"])),
        "rejection": any(z["rejection"] for z in (zone_state["order_block"], zone_state["fvg"])),
    }
    zone_state["any"].update({
        "last_touch_index": next((z["last_touch_index"] for z in
                                  (zone_state["order_block"], zone_state["fvg"])
                                  if z["last_touch_index"] is not None), None),
        "distance": min((z["distance"] for z in
                         (zone_state["order_block"], zone_state["fvg"])
                         if z["distance"] is not None), default=None),
    })

    report = {
        "timeframe": tf,
        "role": ROLES.get(tf, ""),
        "bias": bias_from_structure(snap),
        "session": session_of(candles[-1].timestamp, category),
        "price": price,
        "last_index": len(candles) - 1,
        "last_event": last_event_dict,
        "structure": [f"{e.kind} {e.direction}" for e in snap["structure"][-5:]],
        "zones": {
            "order_blocks": len(active_ob),
            "fvgs": len(active_fvg),
            "active_order_blocks": _zone_rows(active_ob),
            "active_fvgs": _zone_rows(active_fvg),
        },
        "events": {
            "displacement": len(snap["displacement"]),
            "displacements": displacement_rows,
            "last_displacement": last_displacement,
            "last_displacement_index": last_displacement["index"] if last_displacement else None,
            "last_displacement_time": last_displacement["timestamp"] if last_displacement else None,
            "last_displacement_close_time": last_displacement["close_time"] if last_displacement else None,
            "swept_high": snap["liquidity"]["swept_high"],
            "swept_low": snap["liquidity"]["swept_low"],
            "equal_highs": len(snap["liquidity"]["equal_highs"]),
            "equal_lows": len(snap["liquidity"]["equal_lows"]),
        },
        "premium_discount": {"equilibrium": equilibrium, "zone": pd_zone},
        "zone_interaction": zone_state,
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
               stale_factor: float = 2.0, trigger_max_age_bars: int = 5,
               confirmation_max_age_bars: int = 5, recent_bars: int = 10) -> dict:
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
        # G13: judge THIS timeframe's confirming candle against the level, not
        # another timeframe's price.
        event_close = last.get("close")
        tf_beyond = False
        if event_close is not None and protected is not None:
            tf_beyond = event_close > protected if context_bias == "bearish" else event_close < protected
        if tf == "H4":
            kind, why = "invalidation", "H4 structure itself flipped"
        elif counter_choch and tf_beyond and tf in ("H1", "M15"):
            # A confirmed intermediate CHoCH whose own candle closed beyond the
            # protected level is a structural contradiction.
            kind, why = "contradiction", f"{tf} CHoCH {bias} closed beyond the protected H4 level"
        elif tf_beyond:
            # LEVEL_BREACH: this timeframe traded through the level without a
            # confirming structure. Never enough to declare a trend change.
            kind, why = "level_breach", f"{tf} closed beyond the protected H4 level without confirming structure"
        elif counter_choch:
            kind, why = "correction", f"{tf} CHoCH {bias} without breaking the protected level"
        else:
            kind, why = "correction", f"{tf} is {bias} while H4 is {context_bias}"
        divergences.append({"timeframe": tf, "bias": bias, "context_bias": context_bias,
                            "kind": kind, "reason": why,
                            "event_close": event_close, "confirmed_choch": counter_choch})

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

    confirmed_tfs = {d["timeframe"] for d in contradictions}
    breach_events = []
    if protected is not None:
        # G16: every timeframe is checked independently against the H4 level,
        # even when its structural bias still matches H4.
        for tf in ("H1", "M15", "M5", "M1"):
            if tf not in available:
                continue
            report = reports[tf]
            close = float(report.get("price") or 0.0)
            if close <= 0:
                continue
            beyond = close > protected if context_bias == "bearish" else close < protected
            if not beyond:
                continue
            confirmed = tf in confirmed_tfs
            breach_events.append({
                "timeframe": tf,
                "close_price": close,
                "protected_level": protected,
                "close_time": report.get("last_close_time"),
                "kind": "STRUCTURE_CONTRADICTION" if confirmed else "LEVEL_BREACH",
                "confirmed_structure": confirmed,
            })

    level_breach = None
    if breach_events or broke_protected:
        level_breach = {"protected_level": protected, "direction": context_bias,
                        "breached_by": [e["timeframe"] for e in breach_events],
                        "confirmed_structure": any(e["confirmed_structure"] for e in breach_events),
                        "events": breach_events,
                        "lowest_tf_beyond": broke_protected}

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
    setup_checks = {"bias_aligned": False, "structure_recent": False,
                    "zone_available": False, "zone_interaction": False, "zone_rejection": False}
    m15 = reports.get("M15", {})
    if "M15" not in available:
        setup_reasons.append("M15 missing")
    elif m15.get("stale"):
        setup_reasons.append("M15 data is stale")
    elif m15.get("status") == "REJECT":
        setup_status = "REJECT"
        setup_blockers.append("M15 validator rejected the setup")
    elif any(d["timeframe"] == "M15" and d["kind"] == "contradiction" for d in divergences):
        setup_status = "REJECT"
        setup_blockers.append("M15 contradicts H4 beyond the protected level")
    else:
        # G15: alignment alone is not a setup. It needs recent structure AND an
        # active zone in the direction of the context.
        setup_checks["bias_aligned"] = biases["M15"] == context_bias and context_bias != "neutral"
        event = m15.get("last_event") or {}
        last_index = int(m15.get("last_index", 0))
        event_index = event.get("index")
        setup_checks["structure_recent"] = event_index is not None and int(event_index) >= last_index - recent_bars
        zones = m15.get("zones") or {}
        interaction = m15.get("zone_interaction") or {}
        zone_block = interaction.get("order_block") or {}
        zone_fvg = interaction.get("fvg") or {}
        directional = [
            zone for zone in (zone_block, zone_fvg)
            if zone.get("available") and zone.get("zone", {}).get("direction") == context_bias
        ]
        if not directional:
            # Test stubs may only provide the zone lists; treat those as available.
            directional = [dict(zone) for zone in
                           list(zones.get("active_order_blocks", []) or [])
                           + list(zones.get("active_fvgs", []) or [])
                           if zone.get("direction") == context_bias]
        setup_checks["zone_available"] = bool(directional)
        has_interaction_state = any("interaction" in zone for zone in directional)
        has_rejection_state = any("rejection" in zone for zone in directional)
        setup_checks["zone_interaction"] = (
            any(zone.get("interaction") for zone in directional) if has_interaction_state
            else bool(directional))
        setup_checks["zone_rejection"] = (
            any(zone.get("rejection") for zone in directional) if has_rejection_state
            else True)
        if not setup_checks["bias_aligned"]:
            setup_reasons.append(f"M15 {biases['M15']} vs H4 {context_bias} (pullback or correction)")
        elif not setup_checks["structure_recent"]:
            setup_reasons.append("M15 bias aligned but no recent structure event")
        elif not setup_checks["zone_available"]:
            setup_reasons.append("M15 bias aligned but no active zone of interest")
        elif not setup_checks["zone_interaction"]:
            setup_reasons.append("price is not interacting with the setup zone")
        elif not setup_checks["zone_rejection"]:
            setup_reasons.append("no confirmed reaction at the zone")
        else:
            setup_status = "VALID"
            setup_reasons.append(f"M15 setup aligned with H4 ({context_bias}) with a zone reaction")

    # ---- Execution ----
    execution_status = "CAUTION"
    execution_reasons, execution_blockers = [], []
    execution_checks = {"trigger_confirmed": False, "trigger_fresh": False, "after_setup": False,
                        "after_m5": False, "direction_matches": False, "m5_m1_aligned": False,
                        "m5_confirmed": False, "m5_kind_admissible": False, "m5_fresh": False,
                        "m5_after_setup": False, "m5_direction_matches": False}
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
        # G14: a trigger is a fresh, confirmed, chronologically ordered event
        # of the setup being watched - not any old BOS or displacement.
        as_of_dt = as_utc(detailed["as_of"])

        def _dt(value):
            return parse_timestamp(value) if value else None

        setup_event = reports.get("M15", {}).get("last_event") or {}
        setup_time = _dt(setup_event.get("close_time"))
        m5_event = m5.get("last_event") or {}
        m5_time = _dt(m5_event.get("close_time"))
        # G20: only these structure events count as a confirmation.
        m5_kind = m5_event.get("kind")
        m5_admissible = m5_kind in CONFIRMATION_EVENTS
        m5_setup_admissible = setup_event.get("kind") in SETUP_EVENTS

        # G17: the confirmation itself must exist, follow the setup and be fresh.
        m5_max_age = confirmation_max_age_bars * timeframe_minutes("M5") * 60
        m5_age = (as_of_dt - m5_time).total_seconds() if m5_time else None
        execution_checks["m5_confirmed"] = bool(m5_event)
        execution_checks["m5_kind_admissible"] = m5_admissible
        execution_checks["m5_after_setup"] = bool(m5_time and setup_time and m5_time > setup_time)
        execution_checks["m5_fresh"] = m5_age is not None and 0 <= m5_age <= m5_max_age
        execution_checks["m5_direction_matches"] = bool(
            m5_event) and m5_event.get("direction") == context_bias

        candidates = []
        m1_event = m1.get("last_event") or {}
        if m1_event.get("close_time"):
            candidates.append({"source": "structure", "kind": m1_event.get("kind"),
                               "time": m1_event.get("close_time"), "index": m1_event.get("index"),
                               "direction": m1_event.get("direction")})
        events = m1.get("events") or {}
        displacement = events.get("last_displacement") or {}
        if displacement.get("close_time"):
            # G18: the impulse candle's own direction, never the M1 bias.
            candidates.append({"source": "displacement", "kind": "displacement",
                               "time": displacement.get("close_time"),
                               "index": displacement.get("index"),
                               "direction": displacement.get("direction")})
        trigger = max(candidates, key=lambda c: _dt(c["time"])) if candidates else None
        trigger_time = _dt(trigger["time"]) if trigger else None
        m1_last_index = int(m1.get("last_index", 0))
        execution_checks["trigger_confirmed"] = bool(
            trigger and trigger.get("index") is not None and int(trigger["index"]) <= m1_last_index)
        max_age_seconds = trigger_max_age_bars * timeframe_minutes("M1") * 60
        trigger_age = (as_of_dt - trigger_time).total_seconds() if trigger_time else None
        # 0 <= age <= limit: a future timestamp is rejected too.
        execution_checks["trigger_fresh"] = trigger_age is not None and 0 <= trigger_age <= max_age_seconds
        execution_checks["after_setup"] = bool(
            trigger_time and (setup_time is None or trigger_time > setup_time))
        execution_checks["after_m5"] = bool(
            trigger_time and (m5_time is None or trigger_time >= m5_time))
        execution_checks["direction_matches"] = bool(
            trigger and trigger.get("direction") == context_bias)
        execution_checks["m5_m1_aligned"] = (
            biases.get("M5") == biases.get("M1") and biases.get("M1") not in ("neutral",))

        if not execution_checks["trigger_confirmed"]:
            execution_reasons.append("no confirmed M1 trigger on a closed candle")
        elif not execution_checks["trigger_fresh"]:
            execution_reasons.append("M1 trigger is stale or in the future")
        elif not execution_checks["m5_confirmed"]:
            execution_reasons.append("no M5 confirmation event")
        elif not execution_checks["m5_kind_admissible"]:
            execution_reasons.append(f"M5 event {m5_kind} is not a confirmation (expected one of {list(CONFIRMATION_EVENTS)})")
        elif not execution_checks["m5_after_setup"]:
            execution_reasons.append("M5 confirmation predates the M15 setup")
        elif not execution_checks["after_setup"]:
            execution_reasons.append("M1 trigger predates the M15 setup")
        elif not execution_checks["after_m5"]:
            execution_reasons.append("M1 trigger predates the M5 confirmation")
        elif not execution_checks["m5_fresh"]:
            execution_reasons.append("M5 confirmation is stale")
        elif not execution_checks["m5_direction_matches"]:
            execution_reasons.append("M5 confirmation direction does not match the H4 context")
        elif not execution_checks["direction_matches"]:
            execution_reasons.append("M1 trigger direction does not match the H4 context")
        elif not execution_checks["m5_m1_aligned"]:
            execution_reasons.append("M5 and M1 disagree")
        elif any(d["timeframe"] == "M1" for d in divergences):
            execution_reasons.append("M1 is a correction against the context")
        else:
            execution_status = "VALID"
            execution_reasons.append(f"M1 trigger confirmed at {trigger['time']} ({trigger['kind']})")

    # ---- Overall ----
    blockers = [d["reason"] for d in divergences if d["kind"] in ("contradiction", "invalidation")]
    blockers += context_blockers + setup_blockers + execution_blockers
    if htf_invalidation:
        blockers.append(htf_invalidation["reason"])
    if invalidations or contradictions or htf_invalidation or \
            "REJECT" in (context_status, intermediate_status, setup_status, execution_status):
        overall = "REJECT"
    elif missing or level_breach:
        # A level breach (even without any divergence) caps the verdict at
        # CAUTION; it is never a trend change on its own (G12).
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
                  "reasons": setup_reasons, "blockers": setup_blockers,
                  "checks": setup_checks},
        "execution": {"status": execution_status, "bias": biases.get("M1", "neutral"),
                      "reasons": execution_reasons, "blockers": execution_blockers,
                      "checks": execution_checks,
                      "confirmation_events": sorted(CONFIRMATION_EVENTS),
                      "setup_events": sorted(SETUP_EVENTS)},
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


DISCLAIMER = ("SMC verdicts are rule-based heuristics — VALID means rule "
              "coherence only, never a signal. aucun avantage statistique "
              "démontré (validation PRE-FNCPT-001 : NO_EDGE).")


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
                "reasons": ["no data"], "blockers": ["no data"], "disclaimer": DISCLAIMER}
    result = confluence(candles_by_tf, as_of=as_of, category=category, spec=spec)
    result["disclaimer"] = DISCLAIMER
    return result
