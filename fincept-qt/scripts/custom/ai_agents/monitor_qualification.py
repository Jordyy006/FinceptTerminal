"""Qualification and research policy for Autonomous Market Monitoring (P4.3).

Pure functions over the persisted P4.2 events: correlate several events into
ONE market situation, drive the qualification state machine, choose a research
profile and decide whether a research may start under the cost policy.

No LLM call, no MT5 access, no order path. The C++ host persists the states,
enforces concurrency and runs the research through the existing Agent Engine.

    analyst.py monitor-qualify --data @batch.json
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

HIERARCHY = ("H4", "H1", "M15", "M5", "M1")

DISCLAIMER = ("SMC verdicts are rule-based heuristics — VALID means rule "
              "coherence only, never a signal. aucun avantage statistique "
              "démontré (validation PRE-FNCPT-001 : NO_EDGE).")
CONTROL_EVENTS = ("LEVEL_BREACH", "STRUCTURE_CONTRADICTION", "HTF_INVALIDATION")

SCENARIOS = ("structural_context", "setup_formation", "execution_confirmation",
             "structural_invalidation", "structural_contradiction")

STATES = ("DETECTED", "QUALIFYING", "AWAITING_CONFIRMATION", "VALIDATED",
          "AI_RESEARCH_PENDING", "AI_RESEARCH_RUNNING", "COMPLETED",
          "IGNORED", "EXPIRED", "INVALIDATED", "BLOCKED", "ERROR")

TRANSITIONS = {
    "DETECTED": {"QUALIFYING", "IGNORED"},
    "QUALIFYING": {"AWAITING_CONFIRMATION", "VALIDATED", "BLOCKED", "INVALIDATED",
                   "EXPIRED", "ERROR", "IGNORED"},
    "AWAITING_CONFIRMATION": {"VALIDATED", "BLOCKED", "INVALIDATED", "EXPIRED", "ERROR"},
    "VALIDATED": {"AI_RESEARCH_PENDING", "IGNORED", "BLOCKED", "EXPIRED"},
    "AI_RESEARCH_PENDING": {"AI_RESEARCH_RUNNING", "BLOCKED", "ERROR"},
    "AI_RESEARCH_RUNNING": {"COMPLETED", "ERROR"},
    "BLOCKED": {"QUALIFYING", "EXPIRED", "IGNORED"},
    "ERROR": {"QUALIFYING", "EXPIRED"},
    # Terminal states: no outgoing transition, so a replayed event can never
    # reopen a COMPLETED situation.
    "COMPLETED": set(), "IGNORED": set(), "EXPIRED": set(), "INVALIDATED": set(),
}

PROFILES = {
    "structural_analysis": ["market_context", "smc_analyst", "risk_analyst",
                            "red_team", "synthesizer"],
    "setup_analysis": ["market_context", "smc_analyst", "bull_researcher",
                       "bear_researcher", "quant_analyst", "red_team", "synthesizer"],
    "execution_analysis": ["market_context", "smc_analyst", "risk_analyst",
                           "bull_researcher", "bear_researcher", "red_team",
                           "synthesizer"],
    "contradiction_analysis": ["smc_analyst", "red_team", "synthesizer"],
    "invalidation_analysis": ["market_context", "smc_analyst", "risk_analyst",
                              "red_team", "synthesizer"],
    "full_market_debate": ["market_context", "smc_analyst", "quant_analyst",
                           "macro_analyst", "news_analyst", "bull_researcher",
                           "bear_researcher", "risk_analyst", "red_team",
                           "synthesizer"],
}

# Agents required for the Agent Engine to call a debate complete.
COMPLETE_DEBATE_AGENTS = ("bull_researcher", "bear_researcher", "red_team")

SCENARIO_PROFILE = {
    "structural_context": "structural_analysis",
    "setup_formation": "setup_analysis",
    "execution_confirmation": "execution_analysis",
    "structural_invalidation": "invalidation_analysis",
    "structural_contradiction": "contradiction_analysis",
}

DEFAULT_POLICY = {
    # Automatic research is OFF until the user enables it explicitly.
    "global_automatic_research_enabled": False,
    "max_research_per_instrument_per_hour": 2,
    "max_research_per_instrument_per_day": 6,
    "max_concurrent_research_sessions": 1,
    "cooldown_seconds_per_instrument": 900,
    "cooldown_seconds_per_policy": 300,
    "max_tokens_per_research": 60000,
    "max_total_tokens_per_day": 200000,
    "correlation_window_seconds": 7200,
    "max_event_age_seconds": 7200,
    "allow_provisional": False,
    "require_zone_rejection_for_execution": True,
    "escalate_validated_execution_to_full": False,
}


# ---------------------------------------------------------------------------
# Small UTC helpers (same rules as monitor_events.py)
# ---------------------------------------------------------------------------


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


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _event_time(event: dict) -> datetime | None:
    # A missing source timestamp stays missing; detected_at is only an age
    # bound, never presented as the event date.
    return _parse_utc(event.get("event_time_utc")) or _parse_utc(event.get("detected_at_utc"))


def _event_key(event: dict) -> str:
    return str(event.get("dedup_key") or event.get("event_id") or "")


def _direction(value) -> str:
    text = str(value or "").lower()
    return text if text in ("bullish", "bearish") else ""


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


# ---------------------------------------------------------------------------
# Scenario, profile and agents
# ---------------------------------------------------------------------------


def scenario_for(event: dict) -> str:
    event_type = str(event.get("event_type") or "")
    timeframe = str(event.get("timeframe") or "")
    if event_type == "HTF_INVALIDATION":
        return "structural_invalidation"
    if event_type in ("STRUCTURE_CONTRADICTION", "LEVEL_BREACH"):
        return "structural_contradiction"
    if timeframe in ("M5", "M1") and event_type in (
            "BOS", "CHOCH", "DISPLACEMENT", "ZONE_REJECTION", "ZONE_INTERACTION"):
        return "execution_confirmation"
    if timeframe == "M15" and event_type in (
            "FVG_FORMED", "ORDER_BLOCK_FORMED", "ZONE_INTERACTION", "ZONE_REJECTION",
            "BOS", "CHOCH"):
        return "setup_formation"
    if timeframe in ("H4", "H1"):
        return "structural_context"
    if event_type in ("BOS", "CHOCH", "LIQUIDITY_SWEEP"):
        return "structural_context"
    return "setup_formation"


def research_profile_for(qualification: dict, policy: dict | None = None) -> str:
    policy = {**DEFAULT_POLICY, **(policy or {})}
    profile = SCENARIO_PROFILE.get(qualification.get("scenario") or "",
                                   "structural_analysis")
    if (profile == "execution_analysis" and policy["escalate_validated_execution_to_full"]
            and qualification.get("state") == "VALIDATED"):
        return "full_market_debate"
    return profile


def agents_for_profile(profile: str) -> list[str]:
    return list(PROFILES.get(profile, []))


def is_complete_debate(profile: str) -> bool:
    return set(COMPLETE_DEBATE_AGENTS) <= set(agents_for_profile(profile))


# ---------------------------------------------------------------------------
# Correlation
# ---------------------------------------------------------------------------


def _freshness(events: list[dict]) -> tuple[bool | None, list[str]]:
    """True/False, or None when no event carries a freshness marker."""
    known, stale = False, []
    for event in events:
        quality = event.get("data_quality")
        if not isinstance(quality, dict) or "stale" not in quality:
            continue
        known = True
        if quality.get("stale"):
            stale.append(_event_key(event))
    if not known:
        return None, []
    return (not stale), stale


def _direction_vote(events: list[dict]) -> tuple[str, dict]:
    weights = {"bullish": 0, "bearish": 0}
    for event in events:
        direction = _direction(event.get("direction"))
        if direction:
            weights[direction] += max(1, int(event.get("priority") or 0))
    if weights["bullish"] == weights["bearish"]:
        return "neutral", weights
    return ("bullish" if weights["bullish"] > weights["bearish"] else "bearish"), weights


def _anchor_time(events: list[dict]) -> str | None:
    """Oldest HTF anchor (else oldest event) - stable while lower TFs join."""
    dated = [( _event_time(e), e) for e in events]
    dated = [(t, e) for t, e in dated if t is not None]
    if not dated:
        return None
    htf = [(t, e) for t, e in dated if e.get("timeframe") in ("H4", "H1")]
    chosen = min(htf, key=lambda p: p[0]) if htf else min(dated, key=lambda p: p[0])
    return _iso(chosen[0])


def _qualification_id(instrument: str, scenario: str, direction: str,
                      anchor: str | None) -> str:
    material = "|".join([instrument, scenario, direction, anchor or ""])
    return hashlib.sha1(material.encode("utf-8")).hexdigest()


def _check(check_id: str, ok, detail: str, severity: str) -> dict:
    return {"id": check_id, "ok": ok, "detail": detail, "severity": severity}


def _chronology(events: list[dict]) -> tuple[bool | None, str]:
    times = {}
    for event in events:
        tf = event.get("timeframe")
        moment = _event_time(event)
        if tf in ("M15", "M5", "M1") and moment is not None:
            times[tf] = max(times.get(tf, moment), moment)
    if "M15" not in times or "M5" not in times:
        return None, "M15 setup or M5 confirmation timestamp missing"
    if times["M5"] < times["M15"]:
        return False, "M5 confirmation precedes the M15 setup"
    if "M1" in times and times["M1"] < times["M5"]:
        return False, "M1 trigger precedes the M5 confirmation"
    return True, "M15 -> M5 -> M1 ordered"


def _context_verdicts(context: dict) -> tuple[str | None, str | None]:
    """Market Context nests the Validator roles under `smc`."""
    smc = (context or {}).get("smc") or {}
    validator = smc.get("validator") or (context or {}).get("validator") or {}
    verdict = validator.get("status") if isinstance(validator, dict) else None
    mtf = smc.get("mtf") or {}
    return verdict, mtf.get("verdict")


def _validator_check(validator_verdict: str | None,
                     mtf_verdict: str | None) -> tuple[bool | None, str]:
    if validator_verdict == "VALID":
        return True, "validator=VALID"
    if validator_verdict in ("CAUTION", "REJECT"):
        return False, f"validator={validator_verdict}"
    # NOT_RUN (no strategy spec) or unavailable: the hierarchical MTF verdict
    # is the deterministic gate, never a licence to ignore a real verdict.
    if mtf_verdict in ("VALID", "CAUTION", "REJECT"):
        return mtf_verdict == "VALID", \
            f"validator={validator_verdict or 'unavailable'}; mtf={mtf_verdict}"
    return None, "validator and mtf unavailable"


def qualify_instrument(instrument: dict, policy: dict, now: datetime) -> dict | None:
    symbol = str(instrument.get("symbol") or "")
    category = str(instrument.get("category") or "")
    enabled = bool(instrument.get("enabled", True))
    policy = {**DEFAULT_POLICY, **policy}
    window = int(policy["correlation_window_seconds"])
    max_age = int(policy["max_event_age_seconds"])
    context = instrument.get("context") or {}

    candidates = []
    for event in instrument.get("events") or []:
        if not isinstance(event, dict):
            continue
        status = event.get("confirmation_status")
        if status != "confirmed" and not (policy["allow_provisional"] and status == "provisional"):
            continue
        moment = _event_time(event)
        if moment is not None:
            age = (now - moment).total_seconds()
            if age > max_age or age < -window:
                continue
        candidates.append(event)
    if not candidates:
        return None

    candidates.sort(key=lambda e: (_event_time(e) or now))
    primary = max(candidates, key=lambda e: int(e.get("priority") or 0))
    scenario = scenario_for(primary)
    direction, weights = _direction_vote(candidates)
    anchor = _anchor_time(candidates)
    # Every correlated event is kept: excluding the disagreeing ones would
    # make the alignment check vacuously true.
    sources = candidates
    disagreeing = [e for e in sources
                   if _direction(e.get("direction"))
                   and e.get("event_type") not in CONTROL_EVENTS
                   and (direction == "neutral"
                        or _direction(e.get("direction")) != direction)]

    validator_verdict, mtf_verdict = _context_verdicts(context)
    fresh, stale_keys = _freshness(sources)
    m15_time = max((_event_time(e) for e in sources if e.get("timeframe") == "M15"
                    and _event_time(e)), default=None)
    m5_time = max((_event_time(e) for e in sources if e.get("timeframe") == "M5"
                   and _event_time(e)), default=None)
    chronology_ok, chronology_detail = _chronology(sources)
    rejection = any(e.get("event_type") == "ZONE_REJECTION" for e in sources)
    # The thesis direction is read from the analytic events only: a control
    # event must not vote for the direction it invalidates.
    thesis_direction, _ = _direction_vote(
        [e for e in sources if e.get("event_type") not in CONTROL_EVENTS])
    opposite_htf = [e for e in sources
                    if e.get("event_type") == "HTF_INVALIDATION"
                    and _direction(e.get("direction"))
                    and thesis_direction in ("bullish", "bearish")
                    and _direction(e.get("direction")) != thesis_direction]

    checks = [
        _check("sources_confirmed",
               all(e.get("confirmation_status") == "confirmed" for e in sources),
               "every source event is confirmed", "block"),
        _check("data_fresh", fresh,
               "stale events: " + ",".join(stale_keys) if stale_keys
               else "no stale event", "block"),
        _check("direction_aligned",
               direction != "neutral" and not disagreeing,
               f"weighted direction {direction} {weights}; "
               f"{len(disagreeing)} event(s) disagree", "block"),
        _check("validator_verdict", *_validator_check(validator_verdict, mtf_verdict),
               "block"),
        _check("mtf_verdict",
               None if mtf_verdict not in ("VALID", "CAUTION", "REJECT")
               else mtf_verdict == "VALID",
               f"mtf={mtf_verdict or 'unavailable'}", "block"),
        _check("no_opposite_htf_invalidation", not opposite_htf,
               "opposite HTF invalidation" if opposite_htf else "none", "block"),
    ]
    if scenario == "execution_confirmation":
        checks.append(_check("chronology", chronology_ok, chronology_detail, "block"))
        if policy["require_zone_rejection_for_execution"]:
            checks.append(_check("zone_rejection", rejection,
                                 "zone rejection present" if rejection else "no confirmed rejection",
                                 "await"))

    blocking = [c for c in checks if c["ok"] is False and c["severity"] == "block"]
    awaiting = [c for c in checks if c["ok"] is not True and c["severity"] == "await"]
    unknown = [c for c in checks if c["ok"] is None and c["severity"] == "block"]

    if not enabled:
        state = "IGNORED"
    elif opposite_htf:
        state = "INVALIDATED"
    elif any(c["id"] in ("direction_aligned", "chronology", "data_fresh")
             and c["ok"] is False for c in checks) \
            or validator_verdict == "REJECT" or mtf_verdict == "REJECT":
        state = "BLOCKED"
    elif blocking or unknown:
        state = "AWAITING_CONFIRMATION"
    elif awaiting:
        state = "AWAITING_CONFIRMATION"
    else:
        state = "VALIDATED"

    next_expected = []
    if scenario == "execution_confirmation":
        if not rejection:
            next_expected.append("confirmed M5 zone rejection")
        if chronology_ok is None:
            next_expected.append("dated M15 setup and M5 confirmation")
    elif scenario == "setup_formation":
        next_expected.append("M5 confirmation of the M15 setup")
    elif scenario == "structural_context":
        next_expected.append("lower-timeframe alignment or a control event")

    return {
        "qualification_id": _qualification_id(symbol, scenario, direction, anchor),
        "instrument": symbol,
        "category": category,
        "scenario": scenario,
        "direction": direction,
        "timeframes": sorted({str(e.get("timeframe") or "") for e in sources if e.get("timeframe")},
                             key=lambda tf: HIERARCHY.index(tf) if tf in HIERARCHY else len(HIERARCHY)),
        "event_ids": [_event_key(e) for e in sources],
        "anchor": anchor,
        "state": state,
        "checks": checks,
        "blockers": [c["detail"] for c in checks if c["ok"] is False],
        "awaiting": [c["detail"] for c in checks if c["ok"] is not True],
        "reasons": [f"{c['id']}: {c['detail']}" for c in checks],
        "next_expected": next_expected,
        "validator_verdict": validator_verdict,
        "mtf_verdict": mtf_verdict,
        "disclaimer": DISCLAIMER,
        "context_hash": instrument.get("context_hash") or (context or {}).get("context_hash"),
        "as_of": instrument.get("as_of"),
        "data_missing": (context.get("data_quality") or {}).get("missing_timeframes") or [],
    }


def qualify(instruments: list[dict], policy: dict | None = None,
            now: datetime | str | None = None) -> dict:
    """Correlate events of every instrument into at most one situation each.

    One instrument can yield several scenarios (e.g. a contradiction while a
    setup forms); they are distinct qualifications with distinct ids.
    """
    if not isinstance(instruments, list):
        raise ValueError("instruments must be a list")
    policy = {**DEFAULT_POLICY, **(policy or {})}
    moment = _parse_utc(now) if now else _now()
    moment = moment or _now()
    qualifications, errors = [], []
    for instrument in instruments:
        if not isinstance(instrument, dict):
            continue
        try:
            scoped = dict(instrument)
            # The host may supply candles instead of a prebuilt context: the
            # existing Market Context Engine (SMC/MTF/Validator) is the only
            # source of the Validator verdict, and it runs in this same call.
            if not isinstance(scoped.get("context"), dict) and scoped.get("candles"):
                from market_context import build_market_context
                from replay import candle_from_dict

                scoped["context"] = build_market_context(
                    str(scoped.get("symbol") or ""),
                    {tf: [candle_from_dict(r) for r in rows]
                     for tf, rows in (scoped.get("candles") or {}).items()},
                    category=str(scoped.get("category") or "auto"),
                    as_of=scoped.get("as_of"))
            result = qualify_instrument(scoped, policy, moment)
            if result:
                qualifications.append(result)
        except Exception as exc:  # isolate one instrument
            errors.append({"symbol": instrument.get("symbol"), "error": f"{type(exc).__name__}: {exc}"})
    # One qualification per instrument: the primary event names the scenario,
    # every other correlated event belongs to the same situation.
    rank = {"VALIDATED": 5, "AWAITING_CONFIRMATION": 4, "BLOCKED": 3,
            "INVALIDATED": 3, "QUALIFYING": 2, "IGNORED": 1}
    merged = {}
    for qualification in qualifications:
        key = qualification["instrument"]
        current = merged.get(key)
        if current is None or rank.get(qualification["state"], 0) > rank.get(current["state"], 0):
            merged[key] = qualification
    return {"engine_version": "fincept-monitor-qualification/1",
            "as_of": _iso(moment), "qualifications": list(merged.values()),
            "errors": errors}


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------


def can_transition(current: str, target: str) -> bool:
    return target in TRANSITIONS.get(current, set())


def transition(current: str, target: str, reason: str,
               at: str | None = None) -> dict:
    if not can_transition(current, target):
        raise ValueError(f"invalid qualification transition {current} -> {target}")
    return {"from": current, "to": target, "reason": reason, "at": at or _iso(_now())}


# ---------------------------------------------------------------------------
# Research policy
# ---------------------------------------------------------------------------


def material_fingerprint(qualification: dict) -> str:
    material = sorted(qualification.get("event_ids") or [])
    material += [qualification.get("context_hash") or "",
                 qualification.get("validator_verdict") or "",
                 qualification.get("direction") or ""]
    return hashlib.sha1("|".join(material).encode("utf-8")).hexdigest()


def trigger_key(qualification: dict, profile: str) -> str:
    material = "|".join([qualification.get("instrument") or "",
                         qualification.get("qualification_id") or "",
                         profile, material_fingerprint(qualification)])
    return hashlib.sha1(material.encode("utf-8")).hexdigest()


def policy_decision(qualification: dict, usage: dict | None = None,
                    policy: dict | None = None,
                    now: datetime | str | None = None) -> dict:
    """May a research start? Never starts one by itself."""
    policy = {**DEFAULT_POLICY, **(policy or {})}
    usage = usage or {}
    moment = _parse_utc(now) if now else _now()
    moment = moment or _now()
    profile = research_profile_for(qualification, policy)
    agents = agents_for_profile(profile)
    key = trigger_key(qualification, profile)
    reasons = []

    if not policy["global_automatic_research_enabled"]:
        reasons.append({"code": "global_disabled", "detail": "automatic research is disabled"})
    if not usage.get("instrument_enabled", True):
        reasons.append({"code": "instrument_disabled", "detail": "instrument monitoring disabled"})
    if qualification.get("state") != "VALIDATED":
        reasons.append({"code": "not_validated",
                        "detail": f"qualification state is {qualification.get('state')}"})
    if usage.get("trigger_seen"):
        reasons.append({"code": "duplicate_trigger",
                        "detail": "this material situation already started a research"})
    if int(usage.get("hour_count", 0)) >= int(policy["max_research_per_instrument_per_hour"]):
        reasons.append({"code": "hour_quota", "detail": "hourly research quota reached"})
    if int(usage.get("day_count", 0)) >= int(policy["max_research_per_instrument_per_day"]):
        reasons.append({"code": "day_quota", "detail": "daily research quota reached"})
    if int(usage.get("concurrent", 0)) >= int(policy["max_concurrent_research_sessions"]):
        reasons.append({"code": "concurrency", "detail": "another research is running"})
    if int(usage.get("tokens_today", 0)) >= int(policy["max_total_tokens_per_day"]):
        reasons.append({"code": "token_budget", "detail": "daily token budget exhausted"})

    last_instrument = _parse_utc(usage.get("last_instrument_at"))
    if last_instrument is not None:
        elapsed = (moment - last_instrument).total_seconds()
        if elapsed < int(policy["cooldown_seconds_per_instrument"]):
            reasons.append({"code": "instrument_cooldown",
                            "detail": f"{int(policy['cooldown_seconds_per_instrument'] - elapsed)} s remaining"})
    last_policy = _parse_utc((usage.get("last_policy_at") or {}).get(profile))
    if last_policy is not None:
        elapsed = (moment - last_policy).total_seconds()
        if elapsed < int(policy["cooldown_seconds_per_policy"]):
            reasons.append({"code": "policy_cooldown",
                            "detail": f"{int(policy['cooldown_seconds_per_policy'] - elapsed)} s remaining"})

    allowed = not reasons
    return {
        "allowed": allowed,
        "state": "AI_RESEARCH_PENDING" if allowed else (
            "IGNORED" if any(r["code"] in ("global_disabled", "instrument_disabled") for r in reasons)
            else "BLOCKED"),
        "profile": profile,
        "agents": agents,
        "complete_debate": is_complete_debate(profile),
        "trigger_key": key,
        "material_fingerprint": material_fingerprint(qualification),
        "reasons": reasons,
        "budget": {
            "max_tokens_per_research": policy["max_tokens_per_research"],
            "tokens_today": usage.get("tokens_today"),
            "remaining_today": max(0, int(policy["max_total_tokens_per_day"])
                                   - int(usage.get("tokens_today") or 0)),
        },
    }
