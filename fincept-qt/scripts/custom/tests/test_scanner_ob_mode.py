"""Scanner ob_mode: strict 02B-1a lifecycle, legacy default, no silent upgrade."""

import sys

from _harness import mk, run

import scanner
from scanner import ScanFilters, evaluate_symbol, scan

UP = []
_base = 100.0
for _ in range(12):
    UP += [_base, _base + 1, _base + 2, _base + 1, _base + 0.2, _base + 0.8]
    _base += 1
FRAMES = {"EURUSD": {"M15": mk(UP, "EURUSD"), "H1": mk(UP, "EURUSD")}}


def _snapshot(last):
    return {
        "structure": [], "fvgs": [], "displacement": [],
        "liquidity": {"swept_high": False, "swept_low": False}, "session": "london",
        "order_blocks": [{"created_index": i} for i in (last - 5, last - 4, last - 4, last - 3)],
        "order_blocks_unique": [{"origin_index": last - 5}, {"origin_index": last - 4},
                                {"origin_index": last - 3}],
        "zone_lifecycle": [
            {"block": {"origin_index": last - 5}, "state": "invalidated"},
            {"block": {"origin_index": last - 4}, "state": "touched"},
            {"block": {"origin_index": last - 3}, "state": "active"},
        ],
    }


def _install(snapshot_builder):
    original = (scanner.analyze, scanner.analyze_mtf)
    scanner.analyze = lambda candles: snapshot_builder(len(candles) - 1)
    scanner.analyze_mtf = lambda usable, **kwargs: {
        "confirm_timeframe": "M15", "bias": "bullish", "confirm_bias": "bullish",
        "verdict": "CAUTION", "alignment": 0.5}
    return original


def _restore(original):
    scanner.analyze, scanner.analyze_mtf = original


def test_default_is_legacy():
    assert ScanFilters().ob_mode == "legacy"
    default = scan(FRAMES)
    legacy = scan(FRAMES, ScanFilters(ob_mode="legacy"))
    assert default["results"] == legacy["results"]
    assert default["filters"]["ob_mode"] == "legacy"


def test_unknown_mode_is_rejected():
    try:
        ScanFilters(ob_mode="aggressive")
        assert False, "unknown mode accepted"
    except ValueError:
        pass


def test_mutated_mode_is_rejected():
    # Dataclasses are mutable: validation must also happen at use time.
    filters = ScanFilters()
    filters.ob_mode = "garbage"
    try:
        evaluate_symbol("EURUSD", FRAMES["EURUSD"], filters)
        assert False, "mutated mode accepted"
    except ValueError:
        pass


def test_strict_only_removes_and_never_upgrades():
    original = _install(_snapshot)
    try:
        legacy = evaluate_symbol("EURUSD", FRAMES["EURUSD"], ScanFilters(require_ob=True))
        strict = evaluate_symbol("EURUSD", FRAMES["EURUSD"],
                                 ScanFilters(require_ob=True, ob_mode="strict"))
    finally:
        _restore(original)
    assert legacy["qualified"] and strict["qualified"]
    assert strict["score"] <= legacy["score"]
    assert "4 OB" in legacy["events"]
    assert "2 OB" in strict["events"]


def test_strict_can_remove_a_qualification():
    def all_invalidated(last):
        snap = _snapshot(last)
        snap["order_blocks_unique"] = [{"origin_index": last - 5}]
        snap["zone_lifecycle"] = [{"block": {"origin_index": last - 5}, "state": "invalidated"}]
        return snap

    original = _install(all_invalidated)
    try:
        legacy = evaluate_symbol("EURUSD", FRAMES["EURUSD"], ScanFilters(require_ob=True))
        strict = evaluate_symbol("EURUSD", FRAMES["EURUSD"],
                                 ScanFilters(require_ob=True, ob_mode="strict"))
    finally:
        _restore(original)
    assert legacy["qualified"] is True
    assert strict["qualified"] is False
    assert "order block" in strict["stages_failed"]


def test_strict_refuses_a_legacy_engine():
    def no_lifecycle(last):
        snap = _snapshot(last)
        snap.pop("zone_lifecycle")
        return snap

    original = _install(no_lifecycle)
    try:
        try:
            evaluate_symbol("EURUSD", FRAMES["EURUSD"], ScanFilters(ob_mode="strict"))
            assert False, "strict accepted a legacy snapshot"
        except RuntimeError as exc:
            assert "zone_lifecycle" in str(exc)
    finally:
        _restore(original)


if __name__ == "__main__":
    sys.exit(run(globals()))
