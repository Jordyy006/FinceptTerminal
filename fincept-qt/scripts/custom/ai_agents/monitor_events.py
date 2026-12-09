"""SMC event normalization for Autonomous Market Monitoring (P4.2).

Pure functions over the payloads the existing engines already publish:
no SMC/MTF recomputation, no LLM, no MT5 access. The host (MonitorCoordinator)
batches every watched instrument into ONE CLI call per cycle, so this module
never causes a process per instrument, timeframe or event.

    analyst.py monitor-events --data @batch.json

Event contract (payload_version 1), fields that cannot be determined are
None/absent rather than invented:
    event_id, dedup_key, instrument, category, timeframe, event_type,
    direction, level, zone, event_time_utc, detected_at_utc, as_of_utc,
    source_topic, source_component, source_reference, confirmation_status,
    candle_closed, data_quality, priority, payload_version.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

TIMEFRAME_SECONDS = {
    "M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800,
}

CONFIRMATION_RANK = {"unconfirmed": 0, "provisional": 1, "confirmed": 2, "invalidated": 3}

EVENT_TYPES = (
    "BOS", "CHOCH", "FVG_FORMED", "ORDER_BLOCK_FORMED", "ZONE_INTERACTION",
    "ZONE_REJECTION", "DISPLACEMENT", "LIQUIDITY_SWEEP", "LEVEL_BREACH",
    "STRUCTURE_CONTRADICTION", "HTF_INVALIDATION",
)

# Deterministic priority: structural importance + timeframe weight, lowered
# for provisional/stale evidence. Priority never upgrades a confirmation.
BASE_PRIORITY = {
    "HTF_INVALIDATION": 100, "STRUCTURE_CONTRADICTION": 90, "LEVEL_BREACH": 70,
    "CHOCH": 65, "BOS": 60, "ZONE_REJECTION": 50, "ZONE_INTERACTION": 40,
    "ORDER_BLOCK_FORMED": 35, "FVG_FORMED": 35, "DISPLACEMENT": 30,
    "LIQUIDITY_SWEEP": 25,
}
TIMEFRAME_BONUS = {"H4": 20, "H1": 15, "M15": 10, "M5": 5, "M1": 0}


def _parse_utc(value) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _now_iso() -> str:
    return _iso(datetime.now(timezone.utc))


def _quality(tf_report: dict, mtf: dict) -> dict:
    """Honest data quality: an absent report is never 'complete'.

    available  the timeframe report exists and carries a usable last_closed
    stale      the engine flagged the timeframe as stale
    missing    timeframes the MTF snapshot declares absent
    complete   available AND fresh AND nothing declared missing
    """
    report = tf_report or {}
    stale = bool(report.get("stale"))
    missing = list((mtf or {}).get("missing") or [])
    available = bool(report) and _parse_utc(report.get("last_closed")) is not None
    return {
        "available": available,
        "stale": stale,
        "age_seconds": report.get("age_seconds"),
        "dropped_unclosed": report.get("dropped_unclosed"),
        "missing_timeframes": missing,
        "complete": available and not stale and not missing,
    }


def _confirmation(tf_report: dict, provisional: bool = False, candle_closed: bool = True) -> str:
    # No closure marker means unknown, never "closed".
    if (tf_report or {}).get("stale") or not (tf_report or {}).get("last_closed"):
        return "unconfirmed"
    if provisional or not candle_closed:
        return "provisional"
    return "confirmed"


def _event(*, instrument: str, category: str, timeframe: str, event_type: str,
           direction: str = "", level=None, zone=None, event_time: str | None = None,
           detected_at: str, as_of: str | None, source_topic: str,
           source_component: str, source_reference: str,
           confirmation_status: str, candle_closed: bool, data_quality: dict,
           payload: dict | None = None) -> dict:
    return {
        "event_id": None,
        "dedup_key": None,
        "instrument": instrument,
        "category": category,
        "timeframe": timeframe,
        "event_type": event_type,
        "direction": direction or "",
        "level": float(level) if isinstance(level, (int, float)) else None,
        "zone": ({"low": float(zone["low"]), "high": float(zone["high"])}
                 if isinstance(zone, dict) and zone.get("low") is not None
                 and zone.get("high") is not None else None),
        "event_time_utc": event_time,
        "detected_at_utc": detected_at,
        "as_of_utc": as_of,
        "source_topic": source_topic,
        "source_component": source_component,
        "source_reference": source_reference,
        "confirmation_status": confirmation_status,
        "candle_closed": bool(candle_closed),
        "data_quality": data_quality,
        "priority": 0,
        "payload_version": 1,
        "payload": payload or {},
    }


def _number_text(value) -> str:
    return f"{float(value):.10g}" if isinstance(value, (int, float)) else ""


def dedup_key(event: dict) -> str:
    """Stable identity: same structure at the same place and time.

    Confirmation status is deliberately absent: a provisional detection that
    confirms later keeps the same key and is promoted, not duplicated.
    """
    zone = event.get("zone") or {}
    place = _number_text(event.get("level"))
    if not place and zone:
        place = f"{_number_text(zone.get('low'))}-{_number_text(zone.get('high'))}"
    return "|".join([
        event.get("instrument") or "",
        event.get("timeframe") or "",
        event.get("event_type") or "",
        event.get("direction") or "",
        place,
        event.get("event_time_utc") or "",
    ])


def event_id(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def priority(event: dict) -> int:
    score = BASE_PRIORITY.get(event.get("event_type") or "", 10)
    score += TIMEFRAME_BONUS.get(event.get("timeframe") or "", 0)
    if event.get("confirmation_status") == "provisional":
        score -= 15
    if (event.get("data_quality") or {}).get("stale"):
        score -= 20
    return max(0, min(100, score))


def normalize(events: list[dict]) -> list[dict]:
    """Assign ids/priorities and keep the best confirmation per identity."""
    merged: dict[str, dict] = {}
    for event in events:
        key = dedup_key(event)
        current = merged.get(key)
        if current and CONFIRMATION_RANK[current["confirmation_status"]] >= \
                CONFIRMATION_RANK[event["confirmation_status"]]:
            continue
        enriched = dict(event)
        enriched["dedup_key"] = key
        enriched["event_id"] = event_id(key)
        enriched["priority"] = priority(enriched)
        merged[key] = enriched
    return list(merged.values())


def extract_mtf_events(symbol: str, category: str, mtf: dict,
                       detected_at: str | None = None) -> list[dict]:
    """Events from one smc:mtf payload (closed candles only)."""
    detected_at = detected_at or _now_iso()
    as_of = mtf.get("as_of")
    events: list[dict] = []
    reports = mtf.get("timeframes") or {}
    for tf_key, report in reports.items():
        if not isinstance(report, dict):
            continue
        tf = report.get("timeframe") or tf_key
        quality = _quality(report, mtf)
        confirmed = _confirmation(report)
        topic = f"datahub:smc:mtf:{symbol}"

        last = report.get("last_event") or {}
        if last.get("kind") in ("BOS", "CHOCH"):
            events.append(_event(
                instrument=symbol, category=category, timeframe=tf,
                event_type=last["kind"], direction=last.get("direction", ""),
                level=last.get("level"),
                # The engine's own confirming-candle timestamp - never a
                # reconstruction from bar indices (they skip market closures).
                event_time=last.get("time"),
                detected_at=detected_at, as_of=as_of, source_topic=topic,
                source_component="mtf.py:last_event",
                source_reference=f"{topic}#/timeframes/{tf}/last_event",
                confirmation_status=confirmed, candle_closed=True,
                data_quality=quality))

        zones = report.get("zones") or {}
        for event_type, field in (("ORDER_BLOCK_FORMED", "active_order_blocks"),
                                  ("FVG_FORMED", "active_fvgs")):
            for position, zone in enumerate(zones.get(field) or []):
                if not isinstance(zone, dict):
                    continue
                events.append(_event(
                    instrument=symbol, category=category, timeframe=tf,
                    event_type=event_type, direction=zone.get("direction", ""),
                    zone={"low": zone.get("low"), "high": zone.get("high")},
                    # No real timestamp for a zone in the published payload.
                    event_time=None,
                    detected_at=detected_at, as_of=as_of, source_topic=topic,
                    source_component=f"mtf.py:zones.{field}",
                    source_reference=f"{topic}#/timeframes/{tf}/zones/{field}/{position}",
                    confirmation_status=confirmed, candle_closed=True,
                    data_quality=quality))

        for position, row in enumerate((report.get("events") or {}).get("displacements") or []):
            if not isinstance(row, dict):
                continue
            events.append(_event(
                instrument=symbol, category=category, timeframe=tf,
                event_type="DISPLACEMENT", direction=row.get("direction", ""),
                level=row.get("close"), event_time=row.get("timestamp"),
                detected_at=detected_at, as_of=as_of, source_topic=topic,
                source_component="mtf.py:events.displacements",
                source_reference=f"{topic}#/timeframes/{tf}/events/displacements/{position}",
                confirmation_status=confirmed, candle_closed=True,
                data_quality=quality))

        interactions = report.get("zone_interaction") or {}
        for zone_kind in ("order_block", "fvg"):
            state = interactions.get(zone_kind) or {}
            if not isinstance(state, dict):
                continue
            for flag, event_type in (("interaction", "ZONE_INTERACTION"),
                                     ("rejection", "ZONE_REJECTION")):
                if not state.get(flag):
                    continue
                events.append(_event(
                    instrument=symbol, category=category, timeframe=tf,
                    event_type=event_type,
                    direction=(state.get("zone") or {}).get("direction", ""),
                    zone=state.get("zone"),
                    # last_touch_index is not a date: leave the time unknown.
                    event_time=None,
                    detected_at=detected_at, as_of=as_of, source_topic=topic,
                    source_component=f"mtf.py:zone_interaction.{zone_kind}.{flag}",
                    source_reference=f"{topic}#/timeframes/{tf}/zone_interaction/{zone_kind}/{flag}",
                    confirmation_status=confirmed, candle_closed=True,
                    data_quality=quality))

    structure_events = mtf.get("structure_events") or {}
    breach = structure_events.get("level_breach") or {}
    breach_events = breach.get("events") or []
    topic = f"datahub:smc:mtf:{symbol}"
    for position, row in enumerate(breach_events):
        if not isinstance(row, dict):
            continue
        event_type = ("STRUCTURE_CONTRADICTION" if row.get("kind") == "STRUCTURE_CONTRADICTION"
                      else "LEVEL_BREACH")
        tf = row.get("timeframe") or "shared"
        report = reports.get(tf) or {}
        events.append(_event(
            instrument=symbol, category=category, timeframe=tf,
            event_type=event_type, direction=breach.get("direction", ""),
            level=row.get("close_price"), event_time=row.get("close_time"),
            detected_at=detected_at, as_of=as_of, source_topic=topic,
            source_component="mtf.py:structure_events.level_breach",
            source_reference=f"{topic}#/structure_events/level_breach/events/{position}",
            confirmation_status=_confirmation(report), candle_closed=True,
            data_quality=_quality(report, mtf)))
    if breach and not breach_events:
        events.append(_event(
            instrument=symbol, category=category, timeframe="H4",
            event_type="LEVEL_BREACH", direction=breach.get("direction", ""),
            level=breach.get("protected_level"), event_time=None,
            detected_at=detected_at, as_of=as_of, source_topic=topic,
            source_component="mtf.py:structure_events.level_breach",
            source_reference=f"{topic}#/structure_events/level_breach",
            confirmation_status=_confirmation(reports.get("H4") or {}), candle_closed=True,
            data_quality=_quality(reports.get("H4") or {}, mtf)))

    breached_tfs = {row.get("timeframe") for row in breach_events if isinstance(row, dict)}
    for position, row in enumerate(structure_events.get("structure_contradiction") or []):
        if not isinstance(row, dict) or row.get("timeframe") in breached_tfs:
            continue
        tf = row.get("timeframe") or "shared"
        events.append(_event(
            instrument=symbol, category=category, timeframe=tf,
            event_type="STRUCTURE_CONTRADICTION", direction=row.get("bias", ""),
            level=row.get("event_close"), event_time=None,
            detected_at=detected_at, as_of=as_of, source_topic=topic,
            source_component="mtf.py:structure_events.structure_contradiction",
            source_reference=f"{topic}#/structure_events/structure_contradiction/{position}",
            confirmation_status=_confirmation(reports.get(tf) or {}), candle_closed=True,
            data_quality=_quality(reports.get(tf) or {}, mtf)))

    htf = structure_events.get("htf_invalidation")
    if isinstance(htf, dict) and htf:
        reason = str(htf.get("reason") or "")
        h4 = reports.get("H4") or {}
        event_time = None
        if "CHoCH" in reason:
            event_time = (h4.get("last_event") or {}).get("close_time")
        events.append(_event(
            instrument=symbol, category=category, timeframe=htf.get("timeframe") or "H4",
            event_type="HTF_INVALIDATION", direction=h4.get("bias", ""),
            level=(h4.get("last_event") or {}).get("level"), event_time=event_time,
            detected_at=detected_at, as_of=as_of, source_topic=topic,
            source_component="mtf.py:structure_events.htf_invalidation",
            source_reference=f"{topic}#/structure_events/htf_invalidation",
            confirmation_status=_confirmation(h4), candle_closed=True,
            data_quality=_quality(h4, mtf), payload={"reason": reason}))
    return events


def sweep_transitions(symbol: str, category: str, mtf: dict,
                      sweep_state: dict | None = None,
                      detected_at: str | None = None) -> tuple[list[dict], dict]:
    """LIQUIDITY_SWEEP events on a false -> true edge, plus the next state.

    The MTF payload exposes only booleans for a sweep (no id, level or time),
    so a persistent sweep must NOT create one event per bar. The returned
    state is persisted by the host (MonitorCoordinator) across restarts, and a
    sweep can only fire again after the source clears it.
    """
    detected_at = detected_at or _now_iso()
    previous_state = sweep_state or {}
    next_state: dict[str, dict] = {}
    events: list[dict] = []
    as_of = (mtf or {}).get("as_of")
    for tf_key, report in ((mtf or {}).get("timeframes") or {}).items():
        if not isinstance(report, dict):
            continue
        tf = report.get("timeframe") or tf_key
        liquidity = report.get("liquidity") or {}
        previous = previous_state.get(tf) or {}
        current = {"swept_high": bool(liquidity.get("swept_high")),
                   "swept_low": bool(liquidity.get("swept_low"))}
        next_state[tf] = current
        quality = _quality(report, mtf)
        confirmed = _confirmation(report)
        topic = f"datahub:smc:mtf:{symbol}"
        for side, direction in (("swept_high", "bearish"), ("swept_low", "bullish")):
            if not current[side] or previous.get(side):
                continue
            events.append(_event(
                instrument=symbol, category=category, timeframe=tf,
                event_type="LIQUIDITY_SWEEP", direction=direction,
                event_time=None, detected_at=detected_at, as_of=as_of,
                source_topic=topic, source_component=f"mtf.py:liquidity.{side}",
                source_reference=f"{topic}#/timeframes/{tf}/liquidity/{side}",
                confirmation_status=confirmed, candle_closed=True,
                data_quality=quality, payload={"edge": "false->true"}))
    return events, next_state


def extract_provisional_events(symbol: str, category: str, timeframe: str,
                               items: list, tf_report: dict,
                               detected_at: str | None = None) -> list[dict]:
    """Provisional detections from smc:provisional - never confirmed."""
    detected_at = detected_at or _now_iso()
    events: list[dict] = []
    topic = f"datahub:smc:provisional:{symbol}:{timeframe}"
    for position, item in enumerate(items or []):
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        zone = None
        if kind in ("BOS", "CHOCH"):
            event_type, direction, level = kind, item.get("direction"), item.get("price")
        elif kind in ("order_block", "fvg"):
            event_type = "ORDER_BLOCK_FORMED" if kind == "order_block" else "FVG_FORMED"
            direction, level = item.get("direction"), None
            zone = {"low": item.get("low"), "high": item.get("high")}
        elif kind == "displacement":
            event_type, direction, level = "DISPLACEMENT", item.get("direction"), item.get("price")
        elif kind in ("equal_high", "equal_low"):
            event_type, direction, level = "LIQUIDITY_SWEEP", item.get("direction"), item.get("price")
        else:
            continue
        events.append(_event(
            instrument=symbol, category=category, timeframe=timeframe,
            event_type=event_type, direction=direction or "", level=level, zone=zone,
            # The forming bar has no source timestamp in the overlay payload:
            # an index-based date would be a guess across market closures.
            event_time=None,
            detected_at=detected_at, as_of=None, source_topic=topic,
            source_component="overlay.py:provisional_overlay",
            source_reference=f"{topic}#/{position}",
            confirmation_status=_confirmation(tf_report, provisional=True),
            candle_closed=False, data_quality=_quality(tf_report, {})))
    return events


def process_batch(batch: dict, detected_at: str | None = None) -> dict:
    """One call for every watched instrument (host-batched, never per event)."""
    if not isinstance(batch, dict):
        raise ValueError("batch must be an object")
    instruments = batch.get("instruments")
    if not isinstance(instruments, list):
        raise ValueError("batch.instruments must be a list")
    detected_at = detected_at or batch.get("detected_at") or _now_iso()
    events: list[dict] = []
    errors: list[dict] = []
    sweep_state_out: dict[str, dict] = {}
    stats = {"instruments": 0, "mtf_events": 0, "provisional_events": 0,
             "sweep_events": 0}
    for row in instruments:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "")
        if not symbol:
            continue
        stats["instruments"] += 1
        category = str(row.get("category") or "")
        mtf = row.get("mtf") if isinstance(row.get("mtf"), dict) else {}
        try:
            if mtf:
                found = extract_mtf_events(symbol, category, mtf, detected_at)
                stats["mtf_events"] += len(found)
                events.extend(found)
                sweeps, next_state = sweep_transitions(
                    symbol, category, mtf,
                    row.get("sweep_state") if isinstance(row.get("sweep_state"), dict) else {},
                    detected_at)
                stats["sweep_events"] += len(sweeps)
                events.extend(sweeps)
                sweep_state_out[symbol] = next_state
            for timeframe, items in (row.get("provisional") or {}).items():
                report = ((mtf.get("timeframes") or {}).get(timeframe) or {})
                if not report:
                    errors.append({"symbol": symbol, "timeframe": timeframe,
                                   "error": "no MTF anchor for provisional events"})
                    continue
                found = extract_provisional_events(symbol, category, timeframe, items,
                                                   report, detected_at)
                stats["provisional_events"] += len(found)
                events.extend(found)
        except Exception as exc:  # isolate one instrument
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}: {exc}"})
    normalized = normalize(events)
    stats["events"] = len(normalized)
    # Merges inside THIS batch only - SQLite duplicates are reported by the host.
    stats["duplicates_merged_in_batch"] = len(events) - len(normalized)
    return {"engine_version": "fincept-monitor-events/1", "detected_at": detected_at,
            "as_of": batch.get("as_of"), "events": normalized, "stats": stats,
            "sweep_state": sweep_state_out, "errors": errors}


def dumps(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, default=str)
