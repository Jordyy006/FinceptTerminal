"""Market Context Engine: shared snapshot, provenance, as_of, no future."""

import json
import sys
from datetime import datetime, timedelta

from _harness import run, tf_series

from market_context import (atr, build_market_context, context_hash,
                             render_context_for_agent)
from mtf import candle_close_time
from smc import parse_timestamp

END = "2026-01-10T00:00:00Z"
STEP = {"M1": 1, "M5": 5, "M15": 15, "H1": 60, "H4": 240}


def zigzag(start=100.0, step=1.0, cycles=8):
    closes, base = [], start
    for _ in range(cycles):
        closes += [base, base + 1.0, base + 2.0, base + 1.0, base + 0.2, base + 0.8]
        base += step
    return closes


UP = zigzag()
DOWN = [200 - value for value in UP]


def series_for(closes, tf, end=END):
    end_dt = datetime.fromisoformat(end.replace("Z", "+00:00"))
    start = (end_dt - timedelta(minutes=STEP[tf] * len(closes))).isoformat().replace("+00:00", "Z")
    return tf_series(closes, tf, start=start)


def frames():
    return {"H4": series_for(DOWN, "H4"), "H1": series_for(DOWN, "H1"),
            "M15": series_for(DOWN, "M15"), "M5": series_for(UP, "M5"),
            "M1": series_for(UP, "M1")}


def context(symbol="Volatility 75 Index", **over):
    data = over.pop("data", frames())
    kwargs = dict(category="synthetic", as_of=END, generated_at=END)
    kwargs.update(over)
    return build_market_context(symbol, data, **kwargs)


def test_shape_provenance_and_hash():
    ctx = context()
    assert ctx["as_of"] == END
    assert ctx["instrument"]["symbol"] == "Volatility 75 Index"
    assert ctx["instrument"]["category"] == "synthetic"
    assert set(ctx["smc"]["per_timeframe"]) == {"H4", "H1", "M15", "M5", "M1"}
    assert ctx["smc"]["mtf"]["verdict"] in ("VALID", "CAUTION", "REJECT")
    assert ctx["provenance"]["inputs"]["timeframes"] == ["H1", "H4", "M1", "M15", "M5"]
    again = context(generated_at="2026-01-11T00:00:00Z")
    assert again["context_hash"] == ctx["context_hash"]
    assert again["provenance"]["generated_at"] != ctx["provenance"]["generated_at"]
    json.dumps(ctx)  # the MCP tool ships this as JSON


def test_unclosed_bars_are_excluded():
    cut = "2026-01-09T23:59:00Z"
    ctx = context(as_of=cut)
    for tf, row in ctx["smc"]["per_timeframe"].items():
        assert parse_timestamp(row["last_close_time"]) <= parse_timestamp(cut), tf
        assert row["dropped_unclosed"] >= 1, tf


def test_missing_timeframe_is_explicit():
    ctx = context(data={"H4": series_for(DOWN, "H4")})
    assert "M1" in ctx["data_quality"]["missing_timeframes"]
    assert ctx["data_quality"]["complete"] is False
    assert ctx["smc"]["mtf"]["verdict"] == "CAUTION"


def test_synthetic_macro_is_not_applicable():
    ctx = context(news_items=[{"title": "Fed", "source": "GDELT", "timestamp": "2026-01-09T10:00:00Z"}],
                  macro_items=[{"title": "CPI", "source": "FRED", "timestamp": "2026-01-09T10:00:00Z"}])
    assert ctx["macro_news"]["not_applicable"] is True
    assert ctx["macro_news"]["use_as_factor"] is False
    assert ctx["macro_news"]["news"][0]["source"] == "GDELT"
    assert ctx["macro_news"]["macro"][0]["timestamp"] == "2026-01-09T10:00:00Z"
    assert "NOT_APPLICABLE" in render_context_for_agent(ctx)


def test_fx_macro_is_applicable():
    ctx = context(symbol="EURUSD", category="fx")
    assert ctx["macro_news"]["not_applicable"] is False
    assert ctx["macro_news"]["use_as_factor"] is True


def test_journal_stats_are_integrated():
    entries = [
        {"symbol": "EURUSD", "session": "london", "timeframe": "M15", "setup": "sweep",
         "r_multiple": 2.0, "executed": True},
        {"symbol": "EURUSD", "session": "asia", "timeframe": "H1", "setup": "ob",
         "r_multiple": -1.0, "executed": True},
    ]
    ctx = context(journal_entries=entries, start_equity=10000)
    stats = ctx["history_stats"]
    assert stats["available"] is True
    assert stats["trades"] == 2
    assert stats["total_r"] == 1.0
    assert "journal" in ctx["data_quality"]["sources"]


def test_validator_roles_are_included():
    ctx = context(spec={"require": {"displacement": True}})
    validator = ctx["smc"]["validator"]
    assert validator["status"] in ("VALID", "CAUTION", "REJECT")
    assert set(validator["roles"]) >= {"context", "intermediate", "setup", "confirmation", "trigger"}


def test_atr_on_known_candles():
    from _harness import mk
    candles = mk([100.0] * 20, spread=1.0)  # high-low = 2 everywhere
    assert atr(candles, period=14) == 2.0
    assert atr(candles[:5], period=14) is None


def test_zones_and_events_are_aggregated():
    ctx = context()
    assert ctx["zones"]["active"]
    assert all("timeframe" in zone and "kind" in zone for zone in ctx["zones"]["active"])
    assert ctx["events"]["structure"]
    assert all("timeframe" in event for event in ctx["events"]["structure"])


def test_context_is_stable_when_future_candles_are_removed():
    cut = "2026-01-09T22:00:00Z"
    cut_dt = parse_timestamp(cut)
    full = context(as_of=cut)
    truncated = {tf: [c for c in rows if candle_close_time(c, tf) <= cut_dt]
                 for tf, rows in frames().items()}
    reduced = context(data=truncated, as_of=cut)

    def strip(per_tf):
        keys = ("bias", "last_event", "zones", "count", "last_closed", "last_close_time")
        return {tf: {k: row.get(k) for k in keys} for tf, row in per_tf.items()}

    assert strip(full["smc"]["per_timeframe"]) == strip(reduced["smc"]["per_timeframe"])


def test_stale_data_is_flagged():
    ctx = context(as_of="2026-03-01T00:00:00Z")
    assert ctx["data_quality"]["stale_timeframes"]


def test_render_is_bounded():
    text = render_context_for_agent(context(), max_chars=400)
    assert len(text) <= 400 + len("\n...[truncated]")
    assert "SMC ENGINE VERDICT" in render_context_for_agent(context())


def test_instrument_category_mapping():
    from market_context import instrument_category
    cases = {"Volatility 75 Index": "synthetic", "EURUSD": "fx", "XAUUSD": "commodity",
             "US30": "index", "NAS100": "index", "BTCUSD": "crypto"}
    for symbol, expected in cases.items():
        assert instrument_category(symbol) == expected, symbol


def test_auto_category_and_explicit_mismatch():
    auto = context(symbol="EURUSD", category="auto")
    assert auto["instrument"]["category"] == "fx"
    assert auto["instrument"]["category_mismatch"] is False

    wrong = context(symbol="EURUSD", category="synthetic")
    assert wrong["instrument"]["category"] == "synthetic"
    assert wrong["instrument"]["category_mismatch"] is True
    assert any("mismatch" in warning for warning in wrong["data_quality"]["warnings"])

    default = context()  # V75 + synthetic
    assert default["instrument"]["category"] == "synthetic"
    assert default["instrument"]["category_mismatch"] is False


if __name__ == "__main__":
    sys.exit(run(globals()))
