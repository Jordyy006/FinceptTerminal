"""P4.2 SMC event normalization on real and contract-faithful payloads."""

import sys

from _harness import run
from test_market_context import END, frames

from mtf import analyze_mtf
import monitor_events as me

REQUIRED = {"event_id", "dedup_key", "instrument", "category", "timeframe", "event_type",
            "direction", "level", "zone", "event_time_utc", "detected_at_utc", "as_of_utc",
            "source_topic", "source_component", "source_reference", "confirmation_status",
            "candle_closed", "data_quality", "priority", "payload_version"}


def _mtf():
    return analyze_mtf(frames(), as_of=END)


def _tf(payload, timeframe):
    return (payload.get("timeframes") or {}).get(timeframe) or {}


def _first(payload, event_type):
    events = me.normalize(me.extract_mtf_events("Volatility 75 Index", "synthetic",
                                                payload, detected_at=END))
    return next(e for e in events if e["event_type"] == event_type), events


def test_event_time_comes_only_from_real_source_timestamps():
    """No date is reconstructed from bar indices (they skip market closures)."""
    mtf = _mtf()
    events = me.normalize(me.extract_mtf_events("V75", "synthetic", mtf, detected_at=END))
    bos = next(e for e in events if e["event_type"] == "BOS")
    assert bos["event_time_utc"] == _tf(mtf, "H4")["last_event"]["time"]
    zone = next(e for e in events if e["event_type"] == "ORDER_BLOCK_FORMED")
    assert zone["event_time_utc"] is None
    interaction = next(e for e in events if e["event_type"] == "ZONE_INTERACTION")
    assert interaction["event_time_utc"] is None
    assert all(e["detected_at_utc"] == END for e in events)


def test_real_mtf_payload_yields_normalized_events():
    mtf = _mtf()
    events = me.normalize(me.extract_mtf_events("Volatility 75 Index", "synthetic",
                                                mtf, detected_at=END))
    assert len(events) >= 5, len(events)
    assert len({e["dedup_key"] for e in events}) == len(events)
    for event in events:
        assert REQUIRED <= set(event), REQUIRED - set(event)
        assert event["payload_version"] == 1
        assert event["instrument"] == "Volatility 75 Index"
        assert event["category"] == "synthetic"
        assert event["confirmation_status"] in ("confirmed", "provisional", "unconfirmed")
        assert event["event_type"] in me.EVENT_TYPES
        assert event["source_topic"].startswith("datahub:smc:")
        if event["event_type"] in ("BOS", "CHOCH"):
            assert event["candle_closed"] is True, event
            assert event["event_time_utc"], event
        if event["event_type"] in ("ORDER_BLOCK_FORMED", "ZONE_INTERACTION"):
            # Closed-candle evidence, but no real timestamp in the source.
            assert event["candle_closed"] is True, event
            assert event["event_time_utc"] is None, event
    types = {e["event_type"] for e in events}
    assert "BOS" in types and "LEVEL_BREACH" in types
    bos = next(e for e in events if e["event_type"] == "BOS" and e["timeframe"] == "H4")
    h4 = _tf(mtf, "H4")
    assert bos["level"] == h4["last_event"]["level"]
    assert bos["event_time_utc"] == h4["last_event"]["time"]


def test_control_events_stay_distinct():
    mtf = _mtf()
    payload = dict(mtf)
    payload["structure_events"] = {
        "level_breach": {
            "protected_level": 116957.83, "direction": "bullish",
            "events": [
                {"timeframe": "M15", "close_price": 116800.0,
                 "protected_level": 116957.83, "close_time": "2026-01-09T23:00:00Z",
                 "kind": "LEVEL_BREACH", "confirmed_structure": False},
                {"timeframe": "H1", "close_price": 117100.0,
                 "protected_level": 116957.83, "close_time": "2026-01-09T22:00:00Z",
                 "kind": "STRUCTURE_CONTRADICTION", "confirmed_structure": True}]},
        "structure_contradiction": [],
        "htf_invalidation": {"timeframe": "H4", "kind": "HTF_INVALIDATION",
                             "reason": "H4 validator rejected the scenario"},
    }
    events = me.normalize(me.extract_mtf_events("V75", "synthetic", payload, detected_at=END))
    by_type = {}
    for event in events:
        by_type.setdefault(event["event_type"], []).append(event)
    assert {"LEVEL_BREACH", "STRUCTURE_CONTRADICTION", "HTF_INVALIDATION"} <= set(by_type)
    keys = [e["dedup_key"] for e in events]
    assert len(keys) == len(set(keys))
    assert by_type["LEVEL_BREACH"][0]["event_time_utc"] == "2026-01-09T23:00:00Z"
    assert by_type["HTF_INVALIDATION"][0]["timeframe"] == "H4"


def test_zone_and_dynamics_variants_from_the_real_contract():
    mtf = _mtf()
    payload = dict(mtf)
    timeframes = dict(payload["timeframes"])
    m15 = dict(timeframes["M15"])
    # Shapes copied from mtf.py: _zone_rows, _report's displacement rows and
    # _zone_interaction; the injection makes the variants deterministic.
    m15["zones"] = dict(m15["zones"])
    m15["zones"]["active_fvgs"] = [{"kind": "fvg", "direction": "bullish",
                                   "low": 100.0, "high": 101.0, "created_index": 40}]
    m15["events"] = dict(m15["events"])
    m15["events"]["displacements"] = [{
        "index": 45, "timestamp": "2026-01-09T23:30:00Z",
        "close_time": "2026-01-09T23:45:00Z", "open": 100.0, "close": 102.0,
        "direction": "bullish", "body": 2.0}]
    m15["zone_interaction"] = dict(m15["zone_interaction"])
    m15["zone_interaction"]["order_block"] = {
        "available": True, "interaction": True, "rejection": True,
        "last_touch_index": 46, "distance": 0.0,
        "zone": {"kind": "order_block", "direction": "bearish", "low": 103.0, "high": 104.0}}
    timeframes["M15"] = m15
    payload["timeframes"] = timeframes

    events = me.normalize(me.extract_mtf_events("V75", "synthetic", payload, detected_at=END))
    types = {e["event_type"] for e in events}
    assert {"FVG_FORMED", "DISPLACEMENT", "ZONE_REJECTION"} <= types
    fvg = next(e for e in events if e["event_type"] == "FVG_FORMED")
    assert fvg["zone"] == {"low": 100.0, "high": 101.0}
    assert fvg["event_time_utc"] is None  # created_index is not a date
    displacement = next(e for e in events if e["event_type"] == "DISPLACEMENT")
    assert displacement["event_time_utc"] == "2026-01-09T23:30:00Z"  # real row timestamp
    rejection = next(e for e in events if e["event_type"] == "ZONE_REJECTION")
    assert rejection["event_time_utc"] is None  # last_touch_index is not a date


def test_stale_payload_cannot_confirm():
    mtf = _mtf()
    payload = dict(mtf)
    timeframes = dict(payload["timeframes"])
    h1 = dict(timeframes["H1"])
    h1["stale"] = True
    timeframes["H1"] = h1
    payload["timeframes"] = timeframes
    events = me.normalize(me.extract_mtf_events("V75", "synthetic", payload, detected_at=END))
    for event in events:
        if event["timeframe"] == "H1":
            assert event["confirmation_status"] == "unconfirmed", event
            assert event["data_quality"]["stale"] is True, event


def test_provisional_items_are_never_confirmed():
    mtf = _mtf()
    report = _tf(mtf, "M5")
    boundary = report["last_index"] + 1
    # Mirrors overlay.py _structure_items + provisional_overlay flags exactly.
    items = [{"type": "level", "kind": "BOS", "direction": "bullish",
              "index": boundary, "price": report["price"],
              "confirmed_index": boundary, "label": "BOS",
              "provisional": True, "layer": "structure"}]
    events = me.normalize(me.extract_provisional_events(
        "V75", "synthetic", "M5", items, report, detected_at=END))
    assert len(events) == 1
    event = events[0]
    assert event["confirmation_status"] == "provisional"
    assert event["candle_closed"] is False
    assert event["event_time_utc"] is None  # no source timestamp for a forming bar
    assert event["data_quality"]["stale"] is False
    assert event["data_quality"]["available"] is True


def test_confirmation_promotes_instead_of_duplicating():
    base = {"instrument": "V75", "category": "synthetic", "timeframe": "M15",
            "event_type": "CHOCH", "direction": "bullish", "level": 100.0,
            "zone": None, "event_time_utc": "2026-01-10T00:00:00Z",
            "detected_at_utc": END, "as_of_utc": END, "source_topic": "t",
            "source_component": "c", "source_reference": "r",
            "data_quality": {"stale": False}, "payload_version": 1}
    provisional = dict(base, confirmation_status="provisional", candle_closed=False)
    confirmed = dict(base, confirmation_status="confirmed", candle_closed=True)
    merged = me.normalize([provisional, confirmed])
    assert len(merged) == 1
    assert merged[0]["confirmation_status"] == "confirmed"


def test_priority_is_deterministic_and_never_upgrades_confirmation():
    htf = {"event_type": "HTF_INVALIDATION", "timeframe": "H4",
           "confirmation_status": "provisional", "data_quality": {"stale": False}}
    fvg = {"event_type": "FVG_FORMED", "timeframe": "M1",
           "confirmation_status": "confirmed", "data_quality": {"stale": False}}
    assert me.priority(htf) > me.priority(fvg)
    assert htf["confirmation_status"] == "provisional"
    stale = dict(fvg, data_quality={"stale": True})
    assert me.priority(stale) < me.priority(fvg)
    assert 0 <= me.priority(stale) <= 100


def test_quality_distinguishes_absent_stale_and_missing():
    mtf = _mtf()
    payload = dict(mtf)
    payload["structure_events"] = {
        "level_breach": {"protected_level": 1.0, "direction": "bullish",
                         "events": [
                             {"timeframe": "M99", "close_price": 2.0,
                              "close_time": "2026-01-01T00:00:00Z",
                              "kind": "LEVEL_BREACH", "confirmed_structure": False},
                             {"timeframe": "H1", "close_price": 3.0,
                              "close_time": "2026-01-01T00:01:00Z",
                              "kind": "LEVEL_BREACH", "confirmed_structure": False}]},
        "structure_contradiction": [], "htf_invalidation": None}
    timeframes = dict(payload["timeframes"])
    h1 = dict(timeframes["H1"])
    h1["stale"] = True
    timeframes["H1"] = h1
    payload["timeframes"] = timeframes
    payload["missing"] = ["M1"]
    events = me.normalize(me.extract_mtf_events("V75", "synthetic", payload, detected_at=END))
    by_tf = {e["timeframe"]: e for e in events if e["event_type"] == "LEVEL_BREACH"}
    absent = by_tf["M99"]["data_quality"]
    assert absent["available"] is False and absent["complete"] is False, absent
    stale = by_tf["H1"]["data_quality"]
    assert stale["available"] is True
    assert stale["stale"] is True
    assert stale["complete"] is False
    assert stale["missing_timeframes"] == ["M1"]


def test_sweep_transitions_fire_once_and_reset():
    mtf = _mtf()
    timeframes = dict(mtf["timeframes"])
    m15 = dict(timeframes["M15"])
    m15["liquidity"] = dict(m15["liquidity"])
    m15["liquidity"]["swept_high"] = True
    timeframes["M15"] = m15
    payload = dict(mtf)
    payload["timeframes"] = timeframes

    first, state = me.sweep_transitions("V75", "synthetic", payload, {}, detected_at=END)
    assert [e for e in first if e["timeframe"] == "M15"], first
    assert state["M15"]["swept_high"] is True

    again, state2 = me.sweep_transitions("V75", "synthetic", payload, state, detected_at=END)
    assert [e for e in again if e["timeframe"] == "M15"] == []
    assert state2["M15"]["swept_high"] is True

    cleared = dict(payload)
    cleared_tfs = dict(timeframes)
    cleared_m15 = dict(m15)
    cleared_m15["liquidity"] = dict(m15["liquidity"])
    cleared_m15["liquidity"]["swept_high"] = False
    cleared_tfs["M15"] = cleared_m15
    cleared["timeframes"] = cleared_tfs
    _, state3 = me.sweep_transitions("V75", "synthetic", cleared, state2, detected_at=END)
    assert state3["M15"]["swept_high"] is False

    third, _ = me.sweep_transitions("V75", "synthetic", payload, state3, detected_at=END)
    assert [e for e in third if e["timeframe"] == "M15"], third


def test_batch_isolates_one_instrument_error():
    mtf = _mtf()
    batch = {"as_of": END, "instruments": [
        {"symbol": "V75", "category": "synthetic", "mtf": mtf},
        {"symbol": "BROKEN", "category": "fx", "mtf": mtf}]}
    original = me.extract_mtf_events

    def boom(symbol, *args, **kwargs):
        if symbol == "BROKEN":
            raise ValueError("bad payload")
        return original(symbol, *args, **kwargs)

    me.extract_mtf_events = boom
    try:
        result = me.process_batch(batch, detected_at=END)
    finally:
        me.extract_mtf_events = original
    assert result["stats"]["instruments"] == 2
    assert result["events"], result
    assert any(e["symbol"] == "BROKEN" for e in result["errors"]), result["errors"]
    assert all(e["instrument"] != "BROKEN" for e in result["events"])


if __name__ == "__main__":
    sys.exit(run(globals()))
