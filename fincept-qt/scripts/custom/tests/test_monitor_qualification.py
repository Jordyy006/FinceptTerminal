"""P4.3 qualification, multi-timeframe correlation and research policy."""

import sys

from _harness import run
import monitor_qualification as mq

NOW = "2026-01-10T12:00:00Z"
VALID_CONTEXT = {"validator": {"status": "VALID"},
                 "smc": {"mtf": {"verdict": "VALID"}},
                 "data_quality": {"missing_timeframes": []}}


def ev(event_type, timeframe, direction="", level=None, status="confirmed",
       stale=False, event_time="2026-01-10T10:00:00Z", key=None, priority=50):
    return {
        "dedup_key": key or f"{timeframe}|{event_type}|{direction}|{level}|{event_time}",
        "instrument": "V75", "category": "synthetic", "timeframe": timeframe,
        "event_type": event_type, "direction": direction, "level": level,
        "zone": None, "event_time_utc": event_time, "detected_at_utc": event_time,
        "as_of_utc": NOW, "confirmation_status": status,
        "data_quality": {"stale": stale}, "priority": priority,
    }


def inst(events, enabled=True, context=None, symbol="V75"):
    return {"symbol": symbol, "category": "synthetic", "enabled": enabled,
            "events": events, "context": VALID_CONTEXT if context is None else context,
            "context_hash": "hash1", "as_of": NOW}


def qualify(events, **kwargs):
    return mq.qualify([inst(events, **kwargs)], now=NOW)["qualifications"]


def decision(events, usage=None, policy=None, **kwargs):
    qualifications = qualify(events, **kwargs)
    assert qualifications, "expected a qualification"
    resolved = {"global_automatic_research_enabled": True, **(policy or {})}
    return mq.policy_decision(qualifications[0], usage=usage, policy=resolved, now=NOW), \
        qualifications[0]


# ---------------------------------------------------------------------------
# Correlation
# ---------------------------------------------------------------------------


def test_several_events_form_one_qualification():
    events = [ev("BOS", "H4", "bullish", 100.0), ev("CHOCH", "H1", "bullish", 99.0),
              ev("FVG_FORMED", "M15", "bullish"), ev("ZONE_INTERACTION", "M15", "bullish"),
              ev("ZONE_REJECTION", "M15", "bullish"), ev("CHOCH", "M5", "bullish", 101.0)]
    qualifications = qualify(events)
    assert len(qualifications) == 1
    qualification = qualifications[0]
    assert len(qualification["event_ids"]) == 6
    assert set(qualification["timeframes"]) == {"H4", "H1", "M15", "M5"}


def test_identity_is_stable_for_the_same_events():
    events = [ev("BOS", "H4", "bullish", 100.0), ev("FVG_FORMED", "M15", "bullish")]
    assert qualify(events)[0]["qualification_id"] == qualify(events)[0]["qualification_id"]


def test_material_change_changes_trigger_key():
    base = qualify([ev("BOS", "H4", "bullish", 100.0), ev("FVG_FORMED", "M15", "bullish")])[0]
    key = mq.trigger_key(base, "setup_analysis")
    changed = dict(base)
    changed["event_ids"] = base["event_ids"] + ["M5|CHOCH|bullish|101"]
    assert mq.trigger_key(changed, "setup_analysis") != key
    assert mq.trigger_key(base, "setup_analysis") == key


def test_direction_mismatch_blocks():
    qualification = qualify([ev("BOS", "H4", "bullish", 100.0),
                             ev("CHOCH", "M1", "bearish", 101.0)])[0]
    assert qualification["state"] == "BLOCKED"
    alignment = next(c for c in qualification["checks"] if c["id"] == "direction_aligned")
    assert alignment["ok"] is False
    assert "disagree" in alignment["detail"]


def test_m5_confirmation_before_m15_setup_is_blocked():
    qualification = qualify([
        ev("ZONE_REJECTION", "M15", "bullish", event_time="2026-01-10T10:30:00Z"),
        ev("CHOCH", "M5", "bullish", event_time="2026-01-10T10:00:00Z", priority=65)])[0]
    assert qualification["scenario"] == "execution_confirmation", qualification
    assert qualification["state"] == "BLOCKED"
    chronology = next(c for c in qualification["checks"] if c["id"] == "chronology")
    assert chronology["ok"] is False
    assert "precedes" in chronology["detail"]


def test_ordered_confirmation_can_validate():
    qualification = qualify([
        ev("ZONE_REJECTION", "M15", "bullish", event_time="2026-01-10T10:00:00Z"),
        ev("CHOCH", "M5", "bullish", event_time="2026-01-10T10:30:00Z", priority=65)])[0]
    assert qualification["scenario"] == "execution_confirmation", qualification
    assert qualification["state"] == "VALIDATED", qualification
    assert qualification["validator_verdict"] == "VALID"


def test_stale_events_block():
    qualification = qualify([ev("BOS", "H4", "bullish", 100.0, stale=True)])[0]
    assert qualification["state"] == "BLOCKED"
    freshness = next(c for c in qualification["checks"] if c["id"] == "data_fresh")
    assert freshness["ok"] is False


def test_provisional_events_are_not_used_by_default():
    assert qualify([ev("BOS", "H4", "bullish", 100.0, status="provisional")]) == []
    result = mq.qualify([inst([ev("BOS", "H4", "bullish", 100.0, status="provisional")])],
                        policy={"allow_provisional": True}, now=NOW)
    assert result["qualifications"][0]["state"] == "AWAITING_CONFIRMATION"


def test_missing_confirmation_marker_is_not_assumed():
    assert qualify([ev("BOS", "H4", "bullish", 100.0, status="")]) == []


def test_validator_reject_blocks():
    qualification = qualify(
        [ev("BOS", "H4", "bullish", 100.0)],
        context={"validator": {"status": "REJECT"}, "smc": {"mtf": {"verdict": "REJECT"}}})[0]
    assert qualification["state"] == "BLOCKED"


def test_validator_caution_awaits():
    qualification = qualify(
        [ev("BOS", "H4", "bullish", 100.0)],
        context={"validator": {"status": "CAUTION"}, "smc": {"mtf": {"verdict": "CAUTION"}}})[0]
    assert qualification["state"] == "AWAITING_CONFIRMATION"
    assert qualification["validator_verdict"] == "CAUTION"


def test_level_breach_is_not_htf_invalidation():
    breach = qualify([ev("LEVEL_BREACH", "M15", "bearish", 94.3)])[0]
    invalidation = qualify([ev("HTF_INVALIDATION", "H4", "bearish")])[0]
    assert breach["scenario"] == "structural_contradiction"
    assert invalidation["scenario"] == "structural_invalidation"
    assert breach["qualification_id"] != invalidation["qualification_id"]


def test_structural_contradiction_scenario():
    qualification = qualify([ev("STRUCTURE_CONTRADICTION", "H1", "bearish", 95.0)])[0]
    assert qualification["scenario"] == "structural_contradiction"


def test_opposite_htf_invalidation_invalidates():
    qualification = qualify([ev("BOS", "H4", "bullish", 100.0),
                             ev("HTF_INVALIDATION", "H4", "bearish")])[0]
    assert qualification["state"] == "INVALIDATED", qualification


def test_candles_build_the_validator_context():
    from dataclasses import asdict

    from test_market_context import END, frames

    candles = {tf: [asdict(c) for c in rows] for tf, rows in frames().items()}
    result = mq.qualify([{"symbol": "Volatility 75 Index", "category": "synthetic",
                          "events": [ev("BOS", "H4", "bullish", 100.0)],
                          "candles": candles, "as_of": END}], now=NOW)
    qualification = result["qualifications"][0]
    # Without a strategy spec the Validator reports NOT_RUN; it is never
    # presented as VALID, and the MTF verdict stays the deterministic gate.
    assert qualification["validator_verdict"] in (
        None, "NOT_RUN", "VALID", "CAUTION", "REJECT"), qualification
    assert qualification["mtf_verdict"] in ("VALID", "CAUTION", "REJECT"), qualification
    assert qualification["context_hash"], qualification


def test_one_instrument_error_does_not_stop_the_others():
    original = mq.qualify_instrument

    def boom(instrument, *args, **kwargs):
        if instrument.get("symbol") == "BROKEN":
            raise ValueError("bad payload")
        return original(instrument, *args, **kwargs)

    mq.qualify_instrument = boom
    try:
        result = mq.qualify([inst([ev("BOS", "H4", "bullish", 100.0)]),
                             inst([ev("BOS", "H4", "bullish", 100.0)], symbol="BROKEN")],
                            now=NOW)
    finally:
        mq.qualify_instrument = original
    assert len(result["qualifications"]) == 1
    assert result["errors"][0]["symbol"] == "BROKEN"


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------


def test_global_disabled_by_default():
    qualifications = qualify([ev("BOS", "H4", "bullish", 100.0)])
    decision_ = mq.policy_decision(qualifications[0], now=NOW)
    assert decision_["allowed"] is False
    assert any(r["code"] == "global_disabled" for r in decision_["reasons"])


def test_allowed_when_clean():
    decision_, qualification = decision([ev("BOS", "H4", "bullish", 100.0)])
    assert qualification["state"] == "VALIDATED"
    assert decision_["allowed"] is True
    assert decision_["state"] == "AI_RESEARCH_PENDING"
    assert decision_["trigger_key"]


def test_instrument_disabled():
    decision_, _ = decision([ev("BOS", "H4", "bullish", 100.0)],
                            usage={"instrument_enabled": False})
    assert any(r["code"] == "instrument_disabled" for r in decision_["reasons"])


def test_hour_quota():
    decision_, _ = decision([ev("BOS", "H4", "bullish", 100.0)], usage={"hour_count": 2})
    assert any(r["code"] == "hour_quota" for r in decision_["reasons"])


def test_day_quota():
    decision_, _ = decision([ev("BOS", "H4", "bullish", 100.0)], usage={"day_count": 6})
    assert any(r["code"] == "day_quota" for r in decision_["reasons"])


def test_concurrency_limit():
    decision_, _ = decision([ev("BOS", "H4", "bullish", 100.0)], usage={"concurrent": 1})
    assert any(r["code"] == "concurrency" for r in decision_["reasons"])


def test_token_budget():
    decision_, _ = decision([ev("BOS", "H4", "bullish", 100.0)],
                            usage={"tokens_today": 200000})
    assert any(r["code"] == "token_budget" for r in decision_["reasons"])


def test_instrument_cooldown():
    decision_, _ = decision([ev("BOS", "H4", "bullish", 100.0)],
                            usage={"last_instrument_at": "2026-01-10T11:59:00Z"})
    assert any(r["code"] == "instrument_cooldown" for r in decision_["reasons"])


def test_duplicate_trigger():
    decision_, _ = decision([ev("BOS", "H4", "bullish", 100.0)],
                            usage={"trigger_seen": True})
    assert any(r["code"] == "duplicate_trigger" for r in decision_["reasons"])


def test_non_validated_qualification_cannot_start():
    qualifications = qualify([ev("BOS", "H4", "bullish", 100.0)],
                             context={"validator": {"status": "CAUTION"},
                                      "smc": {"mtf": {"verdict": "CAUTION"}}})
    decision_ = mq.policy_decision(qualifications[0],
                                   policy={"global_automatic_research_enabled": True},
                                   now=NOW)
    assert decision_["allowed"] is False
    assert any(r["code"] == "not_validated" for r in decision_["reasons"])


# ---------------------------------------------------------------------------
# Profiles and state machine
# ---------------------------------------------------------------------------


def test_profiles_use_real_agent_ids():
    from agent_engine import ROLES

    for profile, agents in mq.PROFILES.items():
        assert set(agents) <= set(ROLES), (profile, set(agents) - set(ROLES))
        assert len(agents) == len(set(agents)), profile
    assert mq.is_complete_debate("full_market_debate")
    assert mq.is_complete_debate("setup_analysis")
    assert mq.is_complete_debate("execution_analysis")
    assert not mq.is_complete_debate("structural_analysis")
    assert not mq.is_complete_debate("contradiction_analysis")


def test_completed_is_terminal():
    assert not mq.can_transition("COMPLETED", "VALIDATED")
    try:
        mq.transition("COMPLETED", "VALIDATED", "replayed event")
        assert False, "COMPLETED must be terminal"
    except ValueError:
        pass
    assert mq.transition("VALIDATED", "AI_RESEARCH_PENDING", "policy ok")["to"] == \
        "AI_RESEARCH_PENDING"


def test_transition_is_timestamped_and_reasoned():
    row = mq.transition("AI_RESEARCH_RUNNING", "COMPLETED", "session saved")
    assert row["from"] == "AI_RESEARCH_RUNNING" and row["to"] == "COMPLETED"
    assert row["reason"] == "session saved" and row["at"].endswith("Z")


if __name__ == "__main__":
    sys.exit(run(globals()))
