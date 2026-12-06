"""SMC backtest engine: loader, as_of replay, exits, sizing, gate, checkpoint."""

import sys
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from _harness import ROOT, run

sys.path.insert(0, str(ROOT / "backtest"))

from smc_backtest_engine import (  # noqa: E402
    AsOfSeries, BacktestConfig, EngineState, InstrumentSpec, Position, SmcBacktestEngine,
    SnapshotProvider, build_report, load_checkpoint, load_history, save_checkpoint,
    split_60_20_20,
)
from smc import Candle, SwingPoint  # noqa: E402
from mtf import candle_close_time  # noqa: E402


def _bar(open_, high, low, close, ts="2026-01-01T01:00:00Z"):
    return Candle(symbol="V75", timeframe="M1", timestamp=ts, open=open_, high=high,
                  low=low, close=close, volume=1.0)


def tf_series(closes, tf, start="2026-01-01T00:00:00Z"):
    step = {"M1": 1, "M5": 5, "M15": 15, "H1": 60, "H4": 240}[tf]
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    out = []
    for i, close in enumerate(closes):
        open_ = closes[i - 1] if i else close
        ts = (base + timedelta(minutes=step * i)).isoformat().replace("+00:00", "Z")
        out.append(Candle(symbol="V75", timeframe=tf, timestamp=ts, open=open_,
                          high=max(open_, close) + 0.5, low=min(open_, close) - 0.5,
                          close=close, volume=1.0))
    return out


def _data(n=1000):
    closes = [100 + (i % 20) * 0.1 for i in range(n)]
    return {"M1": tf_series(closes, "M1"), "M5": tf_series(closes[:200], "M5"),
            "M15": tf_series(closes[:100], "M15"), "H1": tf_series(closes[:50], "H1"),
            "H4": tf_series(closes[:20], "H4")}


SNAPSHOT = {"verdict": "VALID", "bias": "bullish",
            "context": {"status": "VALID", "bias": "bullish"},
            "setup": {"status": "VALID", "bias": "bullish"},
            "execution": {"status": "VALID", "bias": "bullish"},
            "timeframes": {"M15": {"count": 10}}}


def _engine(config=None, confluence=None, spec=None):
    spec = spec or InstrumentSpec("V75", point=0.01, digits=2, tick_size=0.01,
                                  tick_value=0.0001, contract_size=1.0, volume_min=0.01,
                                  volume_max=15.0, volume_step=0.001, spread_points=1578)
    config = config or BacktestConfig(symbol="V75", warmup_bars=2, window=50,
                                      category="synthetic")
    engine = SmcBacktestEngine(_data(), spec, config,
                               confluence_fn=confluence or (lambda by_tf, as_of=None, category=None: SNAPSHOT))

    def fake_analysis(tf, as_of):
        return {"swings": [SwingPoint(1, "HL", 99.0)],
                "structure": [SimpleNamespace(index=1, kind="BOS", direction="bullish", level=100.0)],
                "displacement": [], "order_blocks": [], "fvgs": [],
                "liquidity": {"swept_high": False, "swept_low": False}}

    engine.provider.analysis = fake_analysis
    return engine


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


def _rows(n=10, base=None):
    if base is None:
        base = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
    return [{"time": base + i * 60, "open": 100 + i, "high": 101 + i, "low": 99 + i,
             "close": 100.5 + i, "tick_volume": 10} for i in range(n)]


def test_loader_pagination_dedup_and_limit():
    rows = _rows(10)
    calls = []

    def rates(symbol, tf, pos, count):
        calls.append((pos, count))
        return rows[pos:pos + count]

    data, meta = load_history("V75", ["M1"], 8, rates, as_of=datetime(2026, 1, 1, 0, 9, 30, tzinfo=timezone.utc),
                              page_size=3)
    assert len(data["M1"]) == 8
    assert calls == [(0, 3), (3, 3), (6, 2)], calls
    times = [c.timestamp for c in data["M1"]]
    assert len(times) == len(set(times))
    assert times == sorted(times)


def test_loader_drops_forming_bar():
    rows = _rows(10)

    def rates(symbol, tf, pos, count):
        return rows[pos:pos + count]

    data, meta = load_history("V75", ["M1"], 10, rates,
                              as_of=datetime(2026, 1, 1, 0, 8, 30, tzinfo=timezone.utc))
    # 00:08 and 00:09 bars are still forming at 00:08:30.
    assert len(data["M1"]) == 8
    assert meta["M1"]["forming_dropped"] == 2
    assert data["M1"][-1].is_closed is True


def test_loader_reports_gaps():
    rows = [r for i, r in enumerate(_rows(10)) if i != 5]  # one missing bar

    def rates(symbol, tf, pos, count):
        return rows[pos:pos + count]

    data, meta = load_history("V75", ["M1"], 20, rates,
                              as_of=datetime(2026, 1, 1, 0, 20, tzinfo=timezone.utc))
    gaps = meta["M1"]["gaps"]
    assert len(gaps) == 1
    assert gaps[0]["missing_bars"] == 1


def test_loader_hash_is_page_size_independent():
    rows = _rows(12)

    def rates(symbol, tf, pos, count):
        return rows[pos:pos + count]

    as_of = datetime(2026, 1, 1, 1, 0, tzinfo=timezone.utc)
    _, a = load_history("V75", ["M1"], 12, rates, as_of=as_of, page_size=5)
    _, b = load_history("V75", ["M1"], 12, rates, as_of=as_of, page_size=7)
    assert a["M1"]["hash"] == b["M1"]["hash"]


# ---------------------------------------------------------------------------
# as_of replay
# ---------------------------------------------------------------------------


def test_as_of_never_returns_future():
    candles = tf_series([100 + i for i in range(20)], "M1")
    series = AsOfSeries(candles)
    as_of = datetime(2026, 1, 1, 0, 7, 30, tzinfo=timezone.utc)
    visible = series.upto(as_of)
    assert visible
    assert all(candle_close_time(c) <= as_of for c in visible)
    assert len(visible) == series.index_at(as_of)


def test_confluence_only_receives_closed_candles():
    seen = []

    def checking(by_tf, as_of=None, category=None):
        for tf, rows in by_tf.items():
            assert candle_close_time(rows[-1]) <= as_of, (tf, rows[-1].timestamp, as_of)
            seen.append((tf, as_of))
        return SNAPSHOT

    engine = _engine(confluence=checking)
    engine.run(EngineState(cursor=engine.start_cursor() + 20))
    assert seen


# ---------------------------------------------------------------------------
# Instrument specifics and sizing
# ---------------------------------------------------------------------------


def test_spec_from_symbol_info():
    spec = InstrumentSpec.from_symbol_info({
        "name": "Volatility 75 Index", "point": 0.01, "digits": 2,
        "trade_tick_size": 0.01, "trade_tick_value": 0.0001,
        "trade_contract_size": 1.0, "volume_min": 0.01, "volume_max": 15.0,
        "volume_step": 0.001, "spread": 1578, "swap_long": -7.5,
        "swap_short": -7.5, "swap_mode": 5})
    assert spec.tick_size == 0.01
    assert spec.tick_value == 0.0001
    assert spec.volume_max == 15.0


def test_volume_is_capped_and_minimum_is_enforced():
    engine = _engine()
    assert engine._volume(2500) == 15.0
    engine._trades_ref = []
    engine._rejections_ref = Counter()
    position = engine._try_enter("bullish", 500)
    assert position is not None
    assert position.volume == 15.0
    # Same tick convention as the sizing (not contract_size).
    expected_risk = abs(position.entry - position.stop) / 0.01 * 0.0001 * 15.0
    assert abs(position.risk_money - expected_risk) < 1e-12, (position.risk_money, expected_risk)

    strict = _engine(spec=replace(engine.spec, volume_min=100.0))
    strict._trades_ref = []
    strict._rejections_ref = Counter()
    assert strict._try_enter("bullish", 500) is None
    assert strict._rejections_ref["volume_below_min"] == 1


# ---------------------------------------------------------------------------
# Exits
# ---------------------------------------------------------------------------


def _position():
    return Position("buy", 100.0, 99.0, 102.0, 1.0, 0, "2026-01-01T00:00:00Z", 100.0, 0.0)


def test_sl_is_checked_before_tp_in_the_same_bar():
    engine = _engine()
    event = engine._check_exit(_position(), _bar(100.5, 102.5, 98.5, 101.0))
    assert event == {"price": 99.0, "reason": "SL_FIRST_INTRABAR"}


def test_tp_and_sl_paths():
    engine = _engine()
    assert engine._check_exit(_position(), _bar(100.5, 102.5, 99.5, 101.0)) == {"price": 102.0, "reason": "TP"}
    assert engine._check_exit(_position(), _bar(100.5, 100.8, 98.5, 99.2)) == {"price": 99.0, "reason": "SL"}
    # Gap through the stop fills at the open.
    assert engine._check_exit(_position(), _bar(98.0, 98.2, 97.5, 97.8)) == {"price": 98.0, "reason": "SL"}


# ---------------------------------------------------------------------------
# State machine and gate
# ---------------------------------------------------------------------------


def test_state_mapping():
    engine = _engine()
    assert engine._state_for(None) == "IDLE"
    assert engine._state_for({"verdict": "VALID"}) == "CONFIRMED"
    assert engine._state_for({"verdict": "CAUTION", "context": {"status": "VALID"},
                              "setup": {"status": "CAUTION"}, "timeframes": {"M15": {}}}) == "SETUP_FORMING"
    assert engine._state_for({"verdict": "CAUTION", "context": {"status": "VALID"},
                              "setup": {"status": "CAUTION"}, "timeframes": {}}) == "CONTEXT_READY"
    assert engine._state_for({"verdict": "REJECT", "context": {"status": "VALID"},
                              "setup": {"status": "REJECT"}}) == "INVALIDATED"


def test_only_valid_enters_and_dry_run_never_enters():
    engine = _engine()
    state = engine.run()
    assert state.counters["ENTRY_EXECUTED"] >= 1
    assert state.trades

    dry = _engine(config=BacktestConfig(symbol="V75", warmup_bars=2, window=50,
                                        category="synthetic", dry_run=True))
    dry_state = dry.run()
    assert dry_state.counters["ENTRY_EXECUTED"] == 0
    assert dry_state.trades == []
    assert dry_state.signals["VALID"] >= 1


def test_checkpoint_resume_matches_uninterrupted():
    partial_cfg = BacktestConfig(symbol="V75", warmup_bars=2, window=50,
                                 category="synthetic", max_steps=50)
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "bt.json")
        engine = _engine(config=partial_cfg)
        engine.run(checkpoint_path=path, checkpoint_every=10)
        resumed = _engine(config=replace(partial_cfg, max_steps=0)).run(load_checkpoint(path))
        full = _engine(config=replace(partial_cfg, max_steps=0)).run()
        assert resumed.trades == full.trades
        assert resumed.cursor == full.cursor


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def _trades(n=10):
    return [{"symbol": "V75", "session": "london", "timeframe": "M1", "setup": "smc_mtf",
             "bias": "buy" if i % 2 else "sell", "r_multiple": 1.0 if i % 3 else -1.0,
             "executed": True, "exit_time": f"2026-01-01T{i:02d}:00:00Z",
             "pnl": 10.0 if i % 3 else -10.0,
             "equity_before": 10000.0 + i * 10.0} for i in range(n)]


def test_split_60_20_20_is_temporal():
    trades = _trades(10)
    # One trade is far outside the others: a trade-count split would still cut 6/2/2.
    trades[-1]["exit_time"] = "2026-01-05T00:00:00Z"
    segments = split_60_20_20(trades, start="2026-01-01T00:00:00Z",
                             end="2026-01-05T00:00:00Z")
    assert segments["train"]["trades"] == 9
    assert segments["validation"]["trades"] == 0
    assert segments["test"]["trades"] == 1
    assert segments["train"]["period"]["to"].startswith("2026-01-03T09")


def test_report_has_monte_carlo_and_walk_forward():
    spec = InstrumentSpec("V75", point=0.01, tick_size=0.01, tick_value=0.0001, contract_size=1.0)
    config = BacktestConfig(symbol="V75")
    state = EngineState(cursor=100, trades=_trades(25), counters=Counter({"CLOSED": 25}),
                        signals=Counter({"VALID": 1}), rejections=Counter())
    engine = _engine()
    report = build_report("V75", spec, config, state, {}, engine.provider)
    assert report["monte_carlo"]
    assert "pnl / equity_before" in report["monte_carlo_basis"]
    assert report["walk_forward"]
    assert report["performance"]["trades"] == 25
    assert any("heuristic" in note for note in report["notes"])


def test_snapshot_signature_changes_with_a_new_candle():
    calls = []

    def counting(by_tf, as_of=None, category=None):
        calls.append(as_of)
        return SNAPSHOT

    provider = SnapshotProvider(
        {"M1": tf_series([100 + i for i in range(20)], "M1"),
         "M15": tf_series([100 + i for i in range(20)], "M15")},
        window=50, category="synthetic", confluence_fn=counting)
    provider.analysis = lambda tf, as_of: {
        "structure": [], "displacement": [], "order_blocks": [], "fvgs": [],
        "liquidity": {"swept_high": False, "swept_low": False}}
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    provider.snapshot(base + timedelta(minutes=5))
    provider.snapshot(base + timedelta(minutes=6))  # new candle, same SMC events
    assert len(calls) == 2


def test_entry_fills_at_the_next_bar_open():
    engine = _engine()
    state = engine.run()
    assert state.trades
    for trade in state.trades:
        index = trade["entry_index"]
        assert trade["entry"] == engine.m1[index].open
        assert index > 0


def test_money_convention_is_recorded():
    engine = _engine()
    state = engine.run()
    assert state.trades
    assert all(t["money_convention"] == "tick_value" for t in state.trades)
    fallback = _engine(spec=replace(engine.spec, tick_size=0.0, tick_value=0.0))
    assert fallback.money_convention() == "contract_size_fallback"


if __name__ == "__main__":
    sys.exit(run(globals()))
