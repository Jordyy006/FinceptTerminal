"""Multi-timeframe hierarchy, as_of synchronization, DST and closed bars."""

import sys
from datetime import datetime, timezone

from _harness import mk, run

import mtf
from mtf import (HIERARCHY, align_timeframes, analyze_mtf, candle_close_time,
                 confluence, timeframe_rank)
from smc import SwingPoint, parse_timestamp, session_of
from validator import CAUTION, VALID, validate_roles

# ---------------------------------------------------------------------------
# Time base: UTC parsing, DST, closed bars
# ---------------------------------------------------------------------------


def test_mt5_timestamps_are_utc():
    dt = parse_timestamp("2026-01-15T09:30:00Z")
    assert dt.tzinfo is not None
    assert dt.utcoffset().total_seconds() == 0
    assert (dt.hour, dt.minute) == (9, 30)


def test_london_dst_changes_the_session():
    # 07:30 UTC: winter London opens at 08:00 GMT (still Tokyo), summer at 08:00 BST = 07:00 UTC.
    assert session_of("2026-01-15T07:30:00Z") == "asia"
    assert session_of("2026-07-15T07:30:00Z") == "london"


def test_newyork_dst_changes_the_session():
    # 21:30 UTC: winter New York is 16:30 ET (open), summer 17:30 EDT (closed).
    assert session_of("2026-01-15T21:30:00Z") == "newyork"
    assert session_of("2026-07-15T21:30:00Z") == "other"


def test_dst_transitions_when_london_and_newyork_differ():
    from datetime import datetime, timezone

    from smc import london_offset_hours, newyork_offset_hours

    def utc(y, m, d):
        return datetime(y, m, d, 12, tzinfo=timezone.utc)

    # 2026: US switches on 8 March, the EU on 29 March. Between the two New York
    # is EDT while London is still GMT.
    mid_march = utc(2026, 3, 15)
    assert london_offset_hours(mid_march) == 0
    assert newyork_offset_hours(mid_march) == -4
    # US falls back on 1 November, the EU on 25 October: between the two,
    # London is GMT while New York is still EDT.
    late_october = utc(2026, 10, 27)
    assert london_offset_hours(late_october) == 0
    assert newyork_offset_hours(late_october) == -4
    # 21:30 UTC is 17:30 EDT (closed) on 27 Oct, 16:30 EST (open) on 3 Nov.
    assert session_of("2026-10-27T21:30:00Z") == "other"
    assert session_of("2026-11-03T21:30:00Z") == "newyork"
    # Both standard time after the two transitions.
    assert london_offset_hours(utc(2026, 12, 1)) == 0
    assert newyork_offset_hours(utc(2026, 12, 1)) == -5


def test_instrument_profiles():
    assert session_of("2026-01-15T03:00:00Z", "synthetic") == "continuous"
    assert session_of("2026-01-15T03:00:00Z", "crypto") == "continuous"
    assert session_of("2026-01-15T03:00:00Z", "fx") == "asia"
    assert session_of("2026-01-15T03:00:00Z", "index") == "other"


def test_unclosed_bar_is_dropped():
    candles = mk([100, 101, 102])  # M1, opens at 09:00, 09:01, 09:02
    cut = "2026-01-01T09:02:30Z"   # the third bar closes at 09:03
    aligned = align_timeframes({"M1": candles}, as_of=cut)
    assert aligned["meta"]["M1"]["count"] == 2
    assert aligned["meta"]["M1"]["dropped_unclosed"] == 1
    assert aligned["meta"]["M1"]["last_closed"] == candles[1].timestamp


def test_natural_timestamp_skew_is_not_an_error():
    frames = {"H1": mk([100 + i for i in range(10)], timeframe="H1"),
              "M15": mk([100 + i for i in range(10)], timeframe="M15"),
              "M5": mk([100 + i for i in range(10)], timeframe="M5"),
              "M1": mk([100 + i for i in range(10)], timeframe="M1")}
    aligned = align_timeframes(frames, as_of="2026-01-01T09:20:30Z")
    closed = [aligned["meta"][tf]["last_close_time"] for tf in frames if aligned["meta"][tf]["count"]]
    assert len(set(closed)) == len(closed), closed  # each timeframe has its own last close
    for tf in frames:
        age = aligned["meta"][tf]["age_seconds"]
        assert age is None or age >= 0


def test_stale_data_is_flagged():
    frames = {"H1": mk([100 + i for i in range(5)], timeframe="H1")}
    aligned = align_timeframes(frames, as_of="2026-02-01T00:00:00Z")
    assert aligned["meta"]["H1"]["stale"] is True


def test_multi_tf_has_no_lookahead():
    frames = {"H1": mk([100 + i * 0.5 for i in range(30)], timeframe="H1"),
              "M15": mk([100 + i * 0.5 for i in range(30)], timeframe="M15"),
              "M5": mk([100 + i * 0.5 for i in range(30)], timeframe="M5"),
              "M1": mk([100 + i * 0.5 for i in range(30)], timeframe="M1")}
    as_of = "2026-01-01T09:17:30Z"
    cut = parse_timestamp(as_of)
    truncated = {tf: [c for c in rows if candle_close_time(c, tf) <= cut]
                 for tf, rows in frames.items()}
    full_result = confluence(frames, as_of=as_of)
    cut_result = confluence(truncated, as_of=as_of)

    def strip_dropped(reports):
        return {tf: {k: v for k, v in report.items() if k != "dropped_unclosed"}
                for tf, report in reports.items()}

    assert strip_dropped(full_result["timeframes"]) == strip_dropped(cut_result["timeframes"])


# ---------------------------------------------------------------------------
# Hierarchical verdicts (per-timeframe reports stubbed to isolate the rules)
# ---------------------------------------------------------------------------


DEFAULT_EVENT_TIMES = {"H4": "08:00:00", "H1": "09:00:00", "M15": "09:45:00",
                       "M5": "09:50:00", "M1": "09:57:00"}


def _report(tf, bias, kind="BOS", stale=False, status="VALID", price=1.1000, count=100,
            event_close=None, event_time=None, last_index=99, ob=0, fvg=0,
            disp_index=None, disp_time=None, disp_direction=None, no_event=False,
            zone_state=None):
    event_time = event_time or f"2026-01-01T{DEFAULT_EVENT_TIMES.get(tf, '09:00:00')}Z"
    event_close = price if event_close is None else event_close
    zone_ob = [{"kind": "order_block", "direction": bias, "low": price - 0.01,
                "high": price + 0.01, "created_index": last_index - 5}] if ob else []
    zone_fvg = [{"kind": "fvg", "direction": bias, "low": price - 0.01,
                 "high": price + 0.01, "created_index": last_index - 5}] if fvg else []
    displacement = None
    if disp_index is not None:
        if disp_direction == "bearish":
            d_open, d_close = price + 0.01, price
        else:
            d_open, d_close = price, price + 0.01
        displacement = {"index": disp_index, "timestamp": disp_time, "close_time": disp_time,
                        "open": d_open, "close": d_close,
                        "direction": disp_direction or "bullish",
                        "body": abs(d_close - d_open)}
    last_bar = {"open": price, "high": price + 0.005, "low": price - 0.005, "close": price}
    prev_bar = {"open": price, "high": price + 0.005, "low": price - 0.005, "close": price}
    zone = {"kind": "order_block", "direction": bias, "low": price - 0.02, "high": price + 0.02}
    zone_interaction = {"order_block": {"available": False, "interaction": False,
                                        "rejection": False, "last_touch_index": None,
                                        "distance": None},
                        "fvg": {"available": False, "interaction": False, "rejection": False,
                                "last_touch_index": None, "distance": None},
                        "any": {"available": False, "interaction": False, "rejection": False}}
    if zone_state is not None and not isinstance(zone_state, bool):
        low, high = zone["low"], zone["high"]
        inside = last_bar["high"] >= low and last_bar["low"] <= high
        prev_inside = prev_bar["high"] >= low and prev_bar["low"] <= high
        rejection = False
        if inside:
            if bias == "bullish":
                rejection = (not prev_inside) and last_bar["close"] > last_bar["open"] and last_bar["close"] > high
            else:
                rejection = (not prev_inside) and last_bar["close"] < last_bar["open"] and last_bar["close"] < low
        state = zone_state if isinstance(zone_state, dict) else {"available": True, "interaction": True}
        available = state.get("available", True)
        interaction = state.get("interaction", inside)
        rejection = state.get("rejection", rejection)
        zone_interaction = {"order_block": {"available": available, "interaction": interaction,
                                            "rejection": rejection, "last_touch_index": 98,
                                            "distance": 0.0, "zone": zone},
                            "fvg": {"available": False, "interaction": False, "rejection": False,
                                    "last_touch_index": None, "distance": None},
                            "any": {"available": available, "interaction": interaction,
                                    "rejection": rejection}}
    return {
        "timeframe": tf, "role": mtf.ROLES.get(tf, ""), "bias": bias,
        "last_event": None if no_event else {
            "kind": kind, "direction": bias, "index": last_index - 1, "level": 1.09,
            "close": event_close, "time": event_time, "close_time": event_time},
        "last_index": last_index,
        "count": count, "stale": stale, "status": status, "price": price,
        "last_close_time": "2026-01-01T10:00:00Z",
        "zones": {"order_blocks": len(zone_ob), "fvgs": len(zone_fvg),
                  "active_order_blocks": zone_ob, "active_fvgs": zone_fvg},
        "zone_interaction": zone_interaction,
        "events": {"displacement": 1 if displacement else 0,
                   "last_displacement": displacement,
                   "last_displacement_index": displacement["index"] if displacement else None,
                   "last_displacement_time": displacement["timestamp"] if displacement else None,
                   "last_displacement_close_time": displacement["close_time"] if displacement else None,
                   "swept_high": False, "swept_low": False},
        "session": "london", "age_seconds": 120,
        "last_closed": "2026-01-01T09:59:00Z",
    }


def _run_confluence(reports, swings=None, as_of="2026-01-01T10:00:00Z"):
    fake = {"as_of": as_of, "timeframes": reports,
            "snaps": {"H4": {"swings": swings or []}}, "meta": {}}
    original = mtf.per_timeframe_report
    mtf.per_timeframe_report = lambda *args, **kwargs: fake
    try:
        return mtf.confluence({"H4": [], "H1": [], "M15": [], "M5": [], "M1": []})
    finally:
        mtf.per_timeframe_report = original


def _base(bear=True, zone_state=True):
    bias = "bearish" if bear else "bullish"
    return {tf: _report(tf, bias, ob=1 if tf == "M15" else 0,
                        zone_state=zone_state if tf == "M15" else None)
            for tf in HIERARCHY}


def test_h4_bearish_and_m1_bullish_is_caution_not_reject():
    reports = _base()
    reports["M1"] = _report("M1", "bullish")  # simple correction, no CHoCH
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["verdict"] == "CAUTION", result["verdict"]
    assert [d["timeframe"] for d in result["corrections"]] == ["M1"]
    assert result["contradictions"] == []


def test_m1_choch_without_breaking_protected_level_is_still_correction():
    reports = _base()
    reports["M1"] = _report("M1", "bullish", kind="CHOCH")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["verdict"] == "CAUTION"
    assert all(d["kind"] == "correction" for d in result["divergences"])


def test_structural_break_with_counter_choch_is_reject():
    reports = _base()
    # A confirmed H1 CHoCH beyond the protected level is a structural
    # contradiction (not just a price incursion).
    reports["H1"] = _report("H1", "bullish", kind="CHOCH", price=1.30)
    reports["M5"] = _report("M5", "bullish", kind="CHOCH", price=1.30)
    reports["M1"] = _report("M1", "bullish", kind="CHOCH", price=1.30)
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["broke_protected"] is True
    assert result["verdict"] == "REJECT", result["verdict"]
    assert "H1" in {d["timeframe"] for d in result["contradictions"]}
    assert result["structure_events"]["level_breach"]["confirmed_structure"] is True


def test_level_breach_by_m1_alone_is_caution():
    """A M1 close beyond a H4 level is not a H4 invalidation."""
    reports = _base()
    reports["M1"] = _report("M1", "bullish", kind="CHOCH", price=1.30)
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["broke_protected"] is True
    assert result["verdict"] == "CAUTION", result["verdict"]
    assert result["contradictions"] == []
    assert result["structure_events"]["level_breach"] is not None
    assert result["structure_events"]["level_breach"]["confirmed_structure"] is False
    assert result["structure_events"]["htf_invalidation"] is None


def test_h1_influences_but_does_not_veto():
    reports = _base()
    reports["H1"] = _report("H1", "bullish", kind="CHOCH")  # no level breach
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["intermediate"]["status"] == "CAUTION"
    assert result["verdict"] == "CAUTION", result["verdict"]


def test_h1_alignment_validates_the_context():
    result = _run_confluence(_base(), swings=[SwingPoint(10, "LH", 1.20)])
    assert result["intermediate"]["status"] == "VALID"


def test_htf_invalidation_needs_h4_choch_and_a_contradiction():
    reports = _base()
    reports["H4"] = _report("H4", "bearish", kind="CHOCH")
    reports["H1"] = _report("H1", "bullish", kind="CHOCH", price=1.30)
    reports["M1"] = _report("M1", "bullish", kind="CHOCH", price=1.30)
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["broke_protected"] is True
    assert result["structure_events"]["htf_invalidation"] is not None
    assert result["verdict"] == "REJECT"


def test_h4_choch_alone_is_not_invalidation():
    reports = _base()
    reports["H4"] = _report("H4", "bearish", kind="CHOCH")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["structure_events"]["htf_invalidation"] is None
    assert result["verdict"] == "CAUTION"


# ---------------------------------------------------------------------------
# G12-G15
# ---------------------------------------------------------------------------


def test_g12_level_breach_without_divergence_caps_at_caution():
    reports = _base()
    reports["M1"] = _report("M1", "bearish", price=1.30, event_close=1.30)  # same bias
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["divergences"] == []
    assert result["broke_protected"] is True
    assert result["structure_events"]["level_breach"] is not None
    assert result["verdict"] == "CAUTION", result["verdict"]


def test_g13_m1_breach_does_not_make_an_h1_choch_a_contradiction():
    reports = _base()
    reports["H1"] = _report("H1", "bullish", kind="CHOCH", event_close=1.15)
    reports["M1"] = _report("M1", "bullish", kind="CHOCH", price=1.30, event_close=1.30)
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["contradictions"] == []
    h1 = next(d for d in result["divergences"] if d["timeframe"] == "H1")
    assert h1["kind"] == "correction"
    assert result["structure_events"]["level_breach"] is not None


def test_g13_h1_closing_beyond_with_choch_is_a_contradiction():
    reports = _base()
    reports["H1"] = _report("H1", "bullish", kind="CHOCH", event_close=1.25)
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    h1 = next(d for d in result["divergences"] if d["timeframe"] == "H1")
    assert h1["kind"] == "contradiction"
    assert result["verdict"] == "REJECT"


def test_g14_old_displacement_does_not_validate_execution():
    reports = _base()
    reports["M1"] = _report("M1", "bearish", no_event=True, disp_index=5,
                            disp_time="2026-01-01T08:00:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["status"] == "CAUTION"
    assert result["execution"]["checks"]["trigger_fresh"] is False
    assert any("stale" in reason for reason in result["execution"]["reasons"])


def test_g14_old_bos_does_not_validate_execution():
    reports = _base()
    reports["M1"] = _report("M1", "bearish", event_time="2026-01-01T08:30:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["status"] == "CAUTION"
    assert result["execution"]["checks"]["trigger_fresh"] is False


def test_g14_trigger_before_the_setup_does_not_validate_execution():
    reports = _base()
    reports["M15"] = _report("M15", "bearish", ob=1, event_time="2026-01-01T09:49:00Z")
    reports["M1"] = _report("M1", "bearish", event_time="2026-01-01T09:48:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)],
                             as_of="2026-01-01T09:50:00Z")
    assert result["execution"]["checks"]["trigger_fresh"] is True
    assert result["execution"]["checks"]["after_setup"] is False
    assert result["execution"]["status"] == "CAUTION"
    assert any("predates the M15 setup" in reason for reason in result["execution"]["reasons"])


def test_g15_aligned_m15_without_a_zone_is_not_a_setup():
    reports = _base(zone_state=False)
    reports["M15"] = _report("M15", "bearish", ob=0, fvg=0, kind="BOS", zone_state=False)
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["setup"]["checks"]["bias_aligned"] is True
    assert result["setup"]["checks"]["zone_available"] is False
    assert result["setup"]["status"] == "CAUTION"
    assert any("no active zone" in reason for reason in result["setup"]["reasons"])


# ---------------------------------------------------------------------------
# G19 / G20
# ---------------------------------------------------------------------------


def test_g19_available_zone_without_interaction_is_caution():
    reports = _base()
    reports["M15"] = _report("M15", "bearish", kind="CHOCH", ob=1,
                             zone_state={"available": True, "interaction": False, "rejection": False})
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    checks = result["setup"]["checks"]
    assert checks["zone_available"] is True
    assert checks["zone_interaction"] is False
    assert checks["zone_rejection"] is False
    assert result["setup"]["status"] == "CAUTION"
    assert any("not interacting" in reason for reason in result["setup"]["reasons"])


def test_g19_interaction_without_rejection_is_caution():
    reports = _base()
    reports["M15"] = _report("M15", "bearish", kind="CHOCH", ob=1,
                             zone_state={"available": True, "interaction": True, "rejection": False})
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    checks = result["setup"]["checks"]
    assert checks["zone_available"] is True
    assert checks["zone_interaction"] is True
    assert checks["zone_rejection"] is False
    assert result["setup"]["status"] == "CAUTION"
    assert any("no confirmed reaction" in reason for reason in result["setup"]["reasons"])


def test_g19_zone_reaction_is_a_setup():
    reports = _base()
    reports["M15"] = _report("M15", "bearish", kind="CHOCH", ob=1,
                             zone_state={"available": True, "interaction": True, "rejection": True})
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    checks = result["setup"]["checks"]
    assert all(checks[key] for key in ("zone_available", "zone_interaction", "zone_rejection"))
    assert result["setup"]["status"] == "VALID"


def test_g20_m5_kind_is_reported():
    reports = _base()
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert set(result["execution"]["confirmation_events"]) == {"BOS", "CHOCH"}
    assert set(result["execution"]["setup_events"]) == {"BOS", "CHOCH"}
    assert result["execution"]["checks"]["m5_kind_admissible"] is True


def test_g20_non_admissible_m5_event_is_caution():
    reports = _base()
    reports["M5"] = _report("M5", "bearish", kind="displacement", event_time="2026-01-01T09:50:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["checks"]["m5_kind_admissible"] is False
    assert result["execution"]["status"] == "CAUTION"
    assert any("is not a confirmation" in reason for reason in result["execution"]["reasons"])


def test_g20_sweep_is_not_a_confirmation():
    reports = _base()
    reports["M5"] = _report("M5", "bearish", kind="sweep", event_time="2026-01-01T09:50:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["checks"]["m5_kind_admissible"] is False
    assert result["execution"]["status"] == "CAUTION"


def test_g14_g15_complete_chronological_setup_reaches_valid():
    reports = _base()
    reports["M15"] = _report("M15", "bearish", kind="CHOCH", ob=1,
                             event_time="2026-01-01T09:45:00Z")
    reports["M5"] = _report("M5", "bearish", event_time="2026-01-01T09:50:00Z")
    reports["M1"] = _report("M1", "bearish", event_time="2026-01-01T09:57:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["setup"]["status"] == "VALID"
    assert result["execution"]["status"] == "VALID", result["execution"]
    assert all(result["execution"]["checks"].values()), result["execution"]["checks"]
    assert result["verdict"] == "VALID", (result["verdict"], result["reasons"])


# ---------------------------------------------------------------------------
# G16-G18
# ---------------------------------------------------------------------------


def test_g16_h1_breach_is_recorded_even_when_m1_is_back():
    reports = _base()
    reports["H1"] = _report("H1", "bearish", price=1.25, event_close=1.25)
    reports["M1"] = _report("M1", "bearish", price=1.10)
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    events = result["structure_events"]["level_breach"]["events"]
    h1 = next(e for e in events if e["timeframe"] == "H1")
    assert h1["close_price"] == 1.25
    assert h1["protected_level"] == 1.20
    assert h1["close_time"] == "2026-01-01T10:00:00Z"
    assert h1["kind"] == "LEVEL_BREACH"
    assert h1["confirmed_structure"] is False
    assert result["broke_protected"] is False  # M1 came back below
    assert result["verdict"] == "CAUTION"


def test_g17_m5_before_the_setup_is_caution():
    reports = _base()
    reports["M5"] = _report("M5", "bearish", event_time="2026-01-01T09:40:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["checks"]["m5_after_setup"] is False
    assert result["execution"]["status"] == "CAUTION"
    assert any("M5 confirmation predates" in reason for reason in result["execution"]["reasons"])


def test_g17_missing_m5_confirmation_is_caution():
    reports = _base()
    reports["M5"] = _report("M5", "bearish", no_event=True)
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["checks"]["m5_confirmed"] is False
    assert result["execution"]["status"] == "CAUTION"


def test_g17_stale_m5_confirmation_is_caution():
    reports = _base()
    reports["M15"] = _report("M15", "bearish", ob=1, event_time="2026-01-01T07:40:00Z")
    reports["M5"] = _report("M5", "bearish", event_time="2026-01-01T08:00:00Z")
    reports["M1"] = _report("M1", "bearish", event_time="2026-01-01T09:57:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["checks"]["m5_after_setup"] is True
    assert result["execution"]["checks"]["m5_fresh"] is False
    assert result["execution"]["status"] == "CAUTION"
    assert any("M5 confirmation is stale" in reason for reason in result["execution"]["reasons"])


def test_g18_bearish_displacement_in_bullish_context_is_rejected():
    reports = _base(bear=False)
    reports["M1"] = _report("M1", "bullish", event_time="2026-01-01T09:52:00Z",
                            disp_index=98, disp_time="2026-01-01T09:57:00Z",
                            disp_direction="bearish")
    result = _run_confluence(reports, swings=[SwingPoint(10, "HL", 1.00)])
    assert result["execution"]["checks"]["direction_matches"] is False
    assert result["execution"]["status"] == "CAUTION"


def test_g18_bullish_displacement_in_bearish_context_is_rejected():
    reports = _base()
    reports["M1"] = _report("M1", "bearish", event_time="2026-01-01T09:52:00Z",
                            disp_index=98, disp_time="2026-01-01T09:57:00Z",
                            disp_direction="bullish")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["checks"]["direction_matches"] is False
    assert result["execution"]["status"] == "CAUTION"


def test_g18_displacement_matching_the_context_can_be_retained():
    reports = _base(bear=False)
    reports["M1"] = _report("M1", "bullish", event_time="2026-01-01T09:52:00Z",
                            disp_index=98, disp_time="2026-01-01T09:57:00Z",
                            disp_direction="bullish")
    result = _run_confluence(reports, swings=[SwingPoint(10, "HL", 1.00)])
    assert result["execution"]["checks"]["direction_matches"] is True
    assert result["execution"]["status"] == "VALID"
    assert result["verdict"] == "VALID"


def test_g18_future_trigger_timestamp_is_rejected():
    reports = _base()
    reports["M1"] = _report("M1", "bearish", event_time="2026-01-01T10:05:00Z")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["checks"]["trigger_fresh"] is False
    assert result["execution"]["status"] == "CAUTION"
    assert any("stale or in the future" in reason for reason in result["execution"]["reasons"])


def test_g17_g18_complete_sequence_with_displacement_is_valid():
    reports = _base()
    reports["M15"] = _report("M15", "bearish", kind="CHOCH", ob=1,
                             event_time="2026-01-01T09:45:00Z")
    reports["M5"] = _report("M5", "bearish", event_time="2026-01-01T09:50:00Z")
    reports["M1"] = _report("M1", "bearish", event_time="2026-01-01T09:52:00Z",
                            disp_index=98, disp_time="2026-01-01T09:57:00Z",
                            disp_direction="bearish")
    result = _run_confluence(reports, swings=[SwingPoint(10, "LH", 1.20)])
    assert result["execution"]["checks"]["m5_after_setup"] is True
    assert result["execution"]["checks"]["after_m5"] is True
    assert result["execution"]["status"] == "VALID"
    assert result["verdict"] == "VALID"


def test_validator_reject_on_h4_invalidates_the_context():
    reports = _base()
    reports["H4"]["status"] = "REJECT"
    result = _run_confluence(reports)
    assert result["context"]["status"] == "REJECT"
    assert result["verdict"] == "REJECT"


def test_missing_timeframe_is_explicit_caution():
    reports = _base()
    reports.pop("M1")
    result = _run_confluence(reports)
    assert "M1" in result["missing"]
    assert result["verdict"] == "CAUTION"
    assert result["execution"]["status"] == "CAUTION"
    assert any("M5/M1 missing" in reason for reason in result["execution"]["reasons"])


def test_stale_context_is_caution():
    reports = _base()
    reports["H4"]["stale"] = True
    result = _run_confluence(reports)
    assert result["context"]["status"] == "CAUTION"
    assert result["verdict"] == "CAUTION"


def test_h4_choch_is_fresh_context_not_dominant():
    reports = _base()
    reports["H4"] = _report("H4", "bearish", kind="CHOCH")
    result = _run_confluence(reports)
    assert result["context"]["status"] == "CAUTION"
    assert any("CHoCH" in reason for reason in result["context"]["reasons"])


def test_fully_aligned_setup_is_valid():
    result = _run_confluence(_base(), swings=[SwingPoint(10, "LH", 1.20)])
    assert result["context"]["status"] == "VALID"
    assert result["setup"]["status"] == "VALID"
    assert result["execution"]["status"] == "VALID"
    assert result["verdict"] == "VALID", (result["verdict"], result["reasons"])


# ---------------------------------------------------------------------------
# Validator roles
# ---------------------------------------------------------------------------


def _snap(**over):
    base = {"structure": [], "liquidity": {"swept_high": False, "swept_low": False},
            "displacement": [], "order_blocks": [], "fvgs": [], "session": "london"}
    base.update(over)
    return base


def test_validate_roles_maps_each_timeframe():
    result = validate_roles(
        {"H4": mk([1.0, 1.1], "H4"), "M5": mk([1.0, 1.1])},
        {"H4": _snap(), "M5": _snap(displacement=[3])},
        {"require": {"displacement": True}},
    )
    assert result["roles"]["confirmation"]["status"] == VALID
    assert result["roles"]["trigger"]["status"] == CAUTION  # M1 missing, explicit
    assert "M1" in result["missing"]
    assert result["status"] == CAUTION


def test_hierarchy_ranking_is_explicit():
    ordered = sorted(HIERARCHY, key=timeframe_rank)
    assert ordered == ["M1", "M5", "M15", "H1", "H4"]


def test_mtf_cli_entry_point():
    import json
    import subprocess
    from dataclasses import asdict

    from _harness import ROOT

    frames = {tf: [asdict(c) for c in mk([100 + i * 0.5 for i in range(30)], timeframe=tf)]
              for tf in ("H4", "H1", "M15", "M5", "M1")}
    as_of = "2026-01-01T09:17:30Z"
    out = subprocess.run([sys.executable, str(ROOT / "analyst.py"), "mtf",
                          "--data", "-", "--as-of", as_of],
                         input=json.dumps(frames), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    payload = json.loads(out.stdout)
    assert payload["as_of"] == as_of
    assert set(payload["timeframes"]) == {"H4", "H1", "M15", "M5", "M1"}
    assert payload["verdict"] in ("VALID", "CAUTION", "REJECT")


if __name__ == "__main__":
    sys.exit(run(globals()))
