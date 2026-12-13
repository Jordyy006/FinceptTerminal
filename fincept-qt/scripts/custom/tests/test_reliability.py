"""Reliability: no look-ahead, MTF sync, missing data, reconnect, instruments."""

import sys

from _harness import mk, run

from mtf import analyze_mtf, timeframe_rank
from replay import candle_from_dict
from risk import RiskLimits, size_position
from smc import analyze

SERIES = [
    100, 100.5, 101, 100.8, 99.5, 99, 98.5, 99.2, 100, 101, 102, 103,
    102.5, 101.5, 100.5, 99.5, 98.5, 98, 99, 100, 101, 102, 103, 104,
    103.5, 102.5, 101.5, 100.5, 100, 101, 102, 103, 104, 105, 106, 105.5,
    104.5, 103.5, 102.5, 103.5,
]


def test_structure_never_uses_future_candles():
    candles = mk(SERIES)
    full = analyze(candles)["structure"]
    for k in range(5, len(candles) + 1):
        prefix = analyze(candles[:k])["structure"]
        for event in prefix:
            assert event.index <= k - 1, (k, event)
        # Everything detected before the cut is identical with or without the future.
        past = [e for e in full if e.index < k]
        assert prefix == past, (k, prefix, past)


def test_zones_and_liquidity_never_use_future_candles():
    candles = mk(SERIES)
    for k in range(5, len(candles) + 1):
        snap = analyze(candles[:k])
        for zone in snap["fvgs"]:
            assert zone.created_index <= k - 1
        for zone in snap["order_blocks"]:
            assert zone.created_index <= k - 1
        for swing in snap["liquidity"]["equal_highs"] + snap["liquidity"]["equal_lows"]:
            assert swing.index <= k - 1
        for index in snap["displacement"]:
            assert index <= k - 1


def test_mtf_is_order_independent_and_ranks_explicitly():
    frames = {"H1": mk(SERIES, timeframe="H1"), "M5": mk(SERIES, timeframe="M5"),
              "M15": mk(SERIES, timeframe="M15")}
    a = analyze_mtf(frames)
    b = analyze_mtf(dict(reversed(list(frames.items()))))
    assert a["bias"] == b["bias"]
    assert a["confirm_timeframe"] == b["confirm_timeframe"] == "M5"
    assert a["verdict"] == b["verdict"]
    assert timeframe_rank("H1")[0] > timeframe_rank("M15")[0] > timeframe_rank("M5")[0]


def test_missing_data_is_handled_everywhere():
    assert analyze([])["session"] == "other"
    assert analyze([])["structure"] == []
    empty = analyze_mtf({})
    assert empty["verdict"] == "REJECT" and empty["bias"] == "neutral"
    one_tf = analyze_mtf({"M15": mk(SERIES)})
    assert one_tf["confirm_timeframe"] == "M15"


def test_candle_from_dict_ignores_unknown_fields():
    row = {"symbol": "EURUSD", "timeframe": "M5", "timestamp": "2026-01-01T10:00:00Z",
           "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05, "future_field": 42}
    candle = candle_from_dict(row)
    assert candle.close == 1.05
    assert not hasattr(candle, "future_field")


def test_mt5_instrument_specifics_affect_position_size():
    limits = RiskLimits(max_risk_pct=1.0)
    try:
        size_position(10000, 1.1000, 1.0950, limits)
        raise AssertionError("missing tick_size/tick_value must raise")
    except ValueError:
        pass
    fx = size_position(10000, 1.1000, 1.0950, limits, tick_size=0.00001, tick_value=1.0)
    # 0.0050 price distance = 500 ticks x 1 USD = 500 USD per lot -> 0.2 lots.
    assert abs(fx["volume"] - 0.2) < 1e-9, fx


def test_scanner_isolates_a_failing_symbol():
    import mt5_scanner

    good = mk(SERIES)
    original = mt5_scanner._fetch

    def fake(symbol, timeframes, count):
        if symbol == "BROKEN":
            raise RuntimeError("MT5 reconnect needed")
        return good, {tf: good for tf in timeframes}

    mt5_scanner._fetch = fake
    try:
        data, errors = mt5_scanner.collect(["BROKEN", "OK"], ["M15"], 10)
    finally:
        mt5_scanner._fetch = original
    assert "BROKEN" in errors and "reconnect" in errors["BROKEN"]
    assert "OK" in data and "BROKEN" not in data


def test_forming_bar_is_never_closed():
    from datetime import datetime, timezone

    from mt5_provider import _candle, _split

    as_of = datetime(2026, 1, 1, 10, 5, 30, tzinfo=timezone.utc)

    def row(hour, minute):
        return {"time": int(datetime(2026, 1, 1, hour, minute, tzinfo=timezone.utc).timestamp()),
                "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05, "tick_volume": 10}

    closed = _candle("EURUSD", "M5", row(10, 0), as_of)   # closes 10:05 <= 10:05:30
    forming = _candle("EURUSD", "M5", row(10, 5), as_of)  # closes 10:10
    assert closed.is_closed is True
    assert forming.is_closed is False
    good, last = _split([closed, forming])
    assert len(good) == 1
    assert last is forming


def test_symbol_row_normalization():
    from mt5_provider import _symbol_row

    row = _symbol_row({
        "name": "EURUSD", "description": "Euro vs US Dollar", "path": "Forex/Major",
        "visible": True, "currency_base": "EUR", "currency_profit": "USD", "digits": 5,
        "point": 0.00001, "trade_contract_size": 100000.0, "trade_tick_size": 0.00001,
        "trade_tick_value": 1.0, "volume_min": 0.01, "volume_max": 500.0,
        "volume_step": 0.01, "trade_mode": 4})
    assert row["name"] == "EURUSD"
    assert row["category"] == "fx"
    assert row["visible"] is True
    assert row["trade_tick_value"] == 1.0
    assert row["digits"] == 5

    synthetic = _symbol_row({"name": "Volatility 75 Index", "description": "Synthetic index"})
    assert synthetic["category"] == "synthetic"
    assert synthetic["visible"] is False


if __name__ == "__main__":
    sys.exit(run(globals()))
