"""MT5 batch: ONE session for the whole watchlist, per-symbol isolation."""

import sys
import types

from _harness import ROOT, run

sys.path.insert(0, str(ROOT / "data_providers" / "mt5"))
import mt5_provider  # noqa: E402  (path added above)


class FakeMt5:
    def __init__(self):
        self.initialized = 0
        self.shutdowns = 0
        self.rate_calls = 0
        self.bad_symbols = set()

    def initialize(self):
        self.initialized += 1
        return True

    def shutdown(self):
        self.shutdowns += 1

    def last_error(self):
        return (0, "ok")

    def symbol_info(self, symbol):
        if symbol in self.bad_symbols:
            return None
        return types.SimpleNamespace(visible=True)

    def symbol_select(self, symbol, visible):
        return True

    def copy_rates_from_pos(self, symbol, timeframe, start, count):
        self.rate_calls += 1
        return [1, 2, 3]

    def __getattr__(self, name):
        if name.startswith("TIMEFRAME_"):
            return name
        raise AttributeError(name)


def _with_fake(fake, body):
    saved = (mt5_provider._mt5, mt5_provider._candle, mt5_provider._candle_dict,
             mt5_provider._split, mt5_provider.analyze,
             mt5_provider.provisional_overlay, mt5_provider.analyze_mtf)
    mt5_provider._mt5 = lambda: fake
    mt5_provider._candle = lambda symbol, tf, c, as_of: types.SimpleNamespace(timestamp=c)
    mt5_provider._candle_dict = lambda candle: {"timestamp": candle.timestamp}
    mt5_provider._split = lambda rows: (rows, None)
    mt5_provider.analyze = lambda closed: {"ok": True}
    mt5_provider.provisional_overlay = lambda closed, forming: []
    mt5_provider.analyze_mtf = lambda closed_by_tf, as_of=None: {"verdict": "CAUTION"}
    try:
        return body()
    finally:
        (mt5_provider._mt5, mt5_provider._candle, mt5_provider._candle_dict,
         mt5_provider._split, mt5_provider.analyze,
         mt5_provider.provisional_overlay, mt5_provider.analyze_mtf) = saved


def test_one_session_for_the_whole_watchlist():
    fake = FakeMt5()
    result = _with_fake(fake, lambda: mt5_provider.fetch_mtf_many(
        ["EURUSD", "XAUUSD", "Volatility 75 Index"], ["H4", "M1"]))
    assert fake.initialized == 1, fake.initialized
    assert fake.shutdowns == 1, fake.shutdowns
    assert fake.rate_calls == 6, fake.rate_calls
    assert set(result["symbols"]) == {"EURUSD", "XAUUSD", "Volatility 75 Index"}
    assert result["errors"] == {}


def test_one_bad_symbol_does_not_stop_the_others():
    fake = FakeMt5()
    fake.bad_symbols = {"BAD"}
    result = _with_fake(fake, lambda: mt5_provider.fetch_mtf_many(["GOOD", "BAD"], ["M1"]))
    assert fake.initialized == 1
    assert set(result["symbols"]) == {"GOOD"}
    assert "BAD" in result["errors"]
    assert result["count"] == 1


if __name__ == "__main__":
    sys.exit(run(globals()))
