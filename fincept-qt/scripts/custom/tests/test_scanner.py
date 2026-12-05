"""Multi-market SMC scanner: filters, ranking, errors, notifications."""

import sys

from _harness import mk, run

from scanner import ScanFilters, evaluate_symbol, notification_text, scan

def zigzag(start=100.0, step=1.0, cycles=8):
    """Oscillating trend: real swings, so structure events exist."""
    closes, base = [], start
    for _ in range(cycles):
        closes += [base, base + 1.0, base + 2.0, base + 1.0, base + 0.2, base + 0.8]
        base += step
    return closes


UP = zigzag()
DOWN = [200 - value for value in UP]  # mirrored: bearish structure


def universe():
    return {
        "EURUSD": {"M15": mk(UP, "EURUSD"), "H1": mk(UP, "EURUSD")},
        "GBPUSD": {"M15": mk(DOWN, "GBPUSD"), "H1": mk(DOWN, "GBPUSD")},
    }


def test_unfiltered_scan_matches_everything():
    out = scan(universe())
    assert out["scanned"] == 2
    assert out["matched"] == 2
    assert out["disclaimer"].startswith("SMC confluence is a rule-based heuristic")
    assert out["matches"][0]["score"] >= out["matches"][-1]["score"]


def test_bias_filter():
    out = scan(universe(), ScanFilters(bias="bullish"))
    assert [m["symbol"] for m in out["matches"]] == ["EURUSD"]
    gbp = next(r for r in out["results"] if r["symbol"] == "GBPUSD")
    assert gbp["qualified"] is False
    assert any("bias bullish" in stage for stage in gbp["stages_failed"])


def test_direction_filter_uses_confirm_timeframe():
    out = scan(universe(), ScanFilters(direction="bearish"))
    assert [m["symbol"] for m in out["matches"]] == ["GBPUSD"]
    assert out["matches"][0]["timeframe"] == "M15"  # lowest = confirmation


def test_required_conditions_are_explicit():
    out = scan(universe(), ScanFilters(require_sweep=True, require_displacement=True))
    for result in out["results"]:
        assert "liquidity sweep" in result["stages_failed"] or result["qualified"]
        assert "displacement" in result["stages_failed"] or result["qualified"]


def test_min_alignment_and_score():
    out = scan(universe(), ScanFilters(min_alignment=1.1))
    assert out["matched"] == 0
    out = scan(universe(), ScanFilters(min_score=1e9))
    assert out["matched"] == 0


def test_max_results_and_determinism():
    first = scan(universe(), ScanFilters(max_results=1))
    second = scan(universe(), ScanFilters(max_results=1))
    assert len(first["matches"]) == 1
    assert first["matches"] == second["matches"]


def test_missing_data_is_reported_not_crashing():
    out = scan({"EMPTY": {}, "NODATA": {"M15": []}})
    assert out["scanned"] == 0
    assert set(out["errors"]) == {"EMPTY", "NODATA"}
    assert out["errors"]["EMPTY"] == "no candles"


def test_notification_text():
    out = scan(universe())
    text = notification_text(out["matches"])
    assert text["title"] == "SMC scan: 2 setup(s)"
    assert "EURUSD" in text["message"]
    empty = notification_text([])
    assert empty["message"] == "No setup matched."


def test_evaluate_is_qualified_iff_no_failed_stage():
    for symbol, frames in universe().items():
        result = evaluate_symbol(symbol, frames, ScanFilters(require_fvg=True))
        assert result["qualified"] == (not result["stages_failed"])


if __name__ == "__main__":
    sys.exit(run(globals()))
