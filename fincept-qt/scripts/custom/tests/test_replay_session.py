"""Interactive replay session: masking, seek determinism, simulated trades."""

import sys

from _harness import mk, run

from replay import ReplaySession, Replayer, session_from_payload

SERIES = [100, 101, 102, 101, 100, 99, 98, 99, 100, 101, 102, 103]


def test_initial_mask():
    s = ReplaySession(mk(SERIES), start=3)
    snap = s.snapshot()
    assert snap["cursor"] == 3
    assert len(snap["candles"]) == 4
    assert snap["candles"][-1]["close"] == SERIES[3]


def test_step_and_done():
    s = ReplaySession(mk(SERIES))
    s.step(5)
    assert s.snapshot()["cursor"] == 5
    s.step(100)
    assert s.snapshot()["cursor"] == len(SERIES) - 1
    assert s.snapshot()["done"] is True


def test_play_pause_speed():
    s = ReplaySession(mk(SERIES))
    assert s.playing is False
    assert s.toggle() is True
    assert s.snapshot()["playing"] is True
    s.pause()
    assert s.playing is False
    assert s.set_speed(4.0) == 4.0
    assert s.set_speed(0) == 0.1  # clamped
    assert s.snapshot()["speed"] == 0.1


def test_simulated_trade_and_r_multiple():
    s = ReplaySession(mk(SERIES), start=2, balance=10000, risk_pct=1.0)
    trade = s.open_trade("buy", stop=99.0, entry=101.0, target=104.0)
    assert trade.size > 0
    s.step(3)  # price at index 5 = 99
    closed = s.close_trade(exit_price=99.0)
    assert closed is not None
    assert closed.r_multiple == -1.0, closed.r_multiple
    assert s.realized_r() == -1.0
    assert abs(s.equity() - 9900.0) < 1e-6, s.equity()


def test_seek_backward_forgets_the_future():
    s = ReplaySession(mk(SERIES), start=1)
    s.open_trade("buy", stop=99.0, entry=100.0)
    s.step(4)
    s.close_trade(exit_price=102.0)
    assert len(s.snapshot()["trades"]) == 1
    s.seek(2)  # the position is open again, the closing trade does not exist yet
    snap = s.snapshot()
    assert snap["trades"] == []
    assert snap["position"] is not None
    s.seek(0)  # before the open: nothing
    assert s.snapshot()["position"] is None
    s.seek(5)  # forward again: the same trade is rebuilt
    rebuilt = s.snapshot()
    assert len(rebuilt["trades"]) == 1
    assert rebuilt["trades"][0]["r_multiple"] == 2.0  # entry 100, stop 99, exit 102


def test_analysis_uses_visible_candles_only():
    import json

    s = ReplaySession(mk(SERIES), start=6)
    snap = s.snapshot(with_analysis=True)
    assert "analysis" in snap
    json.dumps(snap)  # the bot receives this over stdout
    for event in snap["analysis"]["structure"]:
        assert event["index"] <= snap["cursor"]
    # No future price ever appears in the returned candles.
    assert max(c["high"] for c in snap["candles"]) <= max(SERIES[:7]) + 0.05 + 1e-9


def test_payload_roundtrip():
    s = ReplaySession(mk(SERIES), start=4)
    s.open_trade("sell", stop=103.0, entry=101.0)
    payload = s.snapshot()
    restored = session_from_payload(payload)
    assert restored.snapshot()["cursor"] == 4
    assert restored.snapshot()["position"]["side"] == "sell"


def test_empty_series():
    s = ReplaySession([])
    snap = s.snapshot(with_analysis=True)
    assert snap["candles"] == []
    assert snap["done"] is True
    assert "analysis" not in snap


def test_legacy_replayer_still_masks():
    candles = mk(SERIES)
    r = Replayer(candles, start=2)
    assert r.visible()[-1] is candles[2]


if __name__ == "__main__":
    sys.exit(run(globals()))
