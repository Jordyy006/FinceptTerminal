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


def test_event_time_is_derived_from_the_candle_anchor():
    report = {"timeframe": "M5", "last_index": 10, "last_closed": "2026-01-10T00:00:00Z"}
    assert me.event_time_from_index(report, 8) == "2026-01-09T23:50:00Z"
    assert me.event_time_from_index(report, 10) == "2026-01-10T00:00:00Z"
    assert me.event_time_from_index(report, 11) is None
    assert me.event_time_from_index(report, -1) is None
    assert me.event_time_from_index({"timeframe": "M5"}, 1) is None
    assert me.provisional_time(report) == "2026-01-10T00:05:00Z"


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
        if event["event_type"] in ("BOS", "CHOCH", "ORDER_BLOCK_FORMED", "ZONE_INTERACTION"):
            assert event["candle_closed"] is True, event
            assert event["event_time_utc"], event
    types = {e["event_type"] for e in events}
    assert "BOS" in types and "LEVEL_BREACH" in types
    bos = next(e for e in events if e["event_type"] == "BOS" and e["timeframe"] == "H4")
    h4 = _tf(mtf, "H4")
    assert bos["level"] == h4["last_event"]["level"]
    assert bos["event_time_utc"] == me.event_time_from_index(h4, h4["last_event"]["index"])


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
    m15["liquidity"] = dict(m15["liquidity"])
    m15["liquidity"]["swept_high"] = True
    timeframes["M15"] = m15
    payload["timeframes"] = timeframes

    events = me.normalize(me.extract_mtf_events("V75", "synthetic", payload, detected_at=END))
    types = {e["event_type"] for e in events}
    assert {"FVG_FORMED", "DISPLACEMENT", "ZONE_REJECTION", "LIQUIDITY_SWEEP"} <= types
    fvg = next(e for e in events if e["event_type"] == "FVG_FORMED")
    assert fvg["zone"] == {"low": 100.0, "high": 101.0}
    assert fvg["event_time_utc"] == me.event_time_from_index(m15, 40)
    sweep = next(e for e in events if e["event_type"] == "LIQUIDITY_SWEEP")
    assert sweep["direction"] == "bearish" and sweep["candle_closed"] is True
    rejection = next(e for e in events if e["event_type"] == "ZONE_REJECTION")
    assert rejection["event_time_utc"] == me.event_time_from_index(m15, 46)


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
    assert event["event_time_utc"] == me.provisional_time(report)
    assert event["data_quality"]["stale"] is False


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
