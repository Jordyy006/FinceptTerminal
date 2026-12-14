"""MT5 server-clock offset: pure function + symbols() payload (fake MT5).

The offset is measured, never assumed: brokers differ (Deriv measured 0 on
2026-12-10 for that terminal/date only — no global offset may be applied).
No real candles are read here.
"""

import sys
import time
import types

from _harness import ROOT

sys.path.insert(0, str(ROOT / "data_providers" / "mt5"))
import mt5_provider  # noqa: E402

failures = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


now = 1_700_000_000.0
check("offset +120 min", mt5_provider.server_offset_minutes(now + 7200, now) == 120.0)
check("offset 0", mt5_provider.server_offset_minutes(now, now) == 0.0)
check("offset -30 min", mt5_provider.server_offset_minutes(now - 1800, now) == -30.0)


class FakeMt5:
    def __init__(self, tick_time):
        self.tick_time = tick_time

    def initialize(self):
        return True

    def shutdown(self):
        return None

    def last_error(self):
        return (0, "ok")

    def symbols_get(self, group="*"):
        return [types.SimpleNamespace(name="EURUSD", visible=True)]

    def symbol_info_tick(self, symbol):
        if self.tick_time is None:
            return None
        return types.SimpleNamespace(time=self.tick_time)


saved = mt5_provider._mt5
try:
    mt5_provider._mt5 = lambda: FakeMt5(int(time.time()) + 60)
    out = mt5_provider.symbols()
    check("symbols() measures offset (~+1 min)",
          "server_offset_min" in out and abs(out["server_offset_min"] - 1.0) < 0.05)
    check("symbols() reports server_time_utc", "server_time_utc" in out)
    check("fresh tick reports age near 0", abs(out.get("server_offset_tick_age_s", 9999)) <= 300)
    class FakeMt5Two:
        def initialize(self):
            return True

        def shutdown(self):
            return None

        def last_error(self):
            return (0, "ok")

        def symbols_get(self, group="*"):
            return [types.SimpleNamespace(name="EURUSD", visible=True),
                    types.SimpleNamespace(name="GBPUSD", visible=True)]

        def symbol_info_tick(self, symbol):
            if symbol == "GBPUSD":
                return types.SimpleNamespace(time=int(time.time()) + 120)
            return None

    mt5_provider._mt5 = lambda: FakeMt5Two()
    out3 = mt5_provider.symbols()
    check("first tickless symbol skipped, second used",
          out3.get("server_offset_symbol") == "GBPUSD"
          and abs(out3["server_offset_min"] - 2.0) < 0.05)
    class FakeMt5Stale:
        def initialize(self):
            return True

        def shutdown(self):
            return None

        def last_error(self):
            return (0, "ok")

        def symbols_get(self, group="*"):
            return [types.SimpleNamespace(name="EURUSD", visible=True)]

        def symbol_info_tick(self, symbol):
            return types.SimpleNamespace(time=int(time.time()) - 3600)

    mt5_provider._mt5 = lambda: FakeMt5Stale()
    out_stale = mt5_provider.symbols()
    check("stale tick: no offset claimed, age reported",
          "server_offset_min" not in out_stale
          and out_stale.get("server_offset_tick_age_s", 0) > 3000)

    mt5_provider._mt5 = lambda: FakeMt5(None)
    out2 = mt5_provider.symbols()
    check("no tick -> no offset key, no exception", "server_offset_min" not in out2)
finally:
    mt5_provider._mt5 = saved

print(f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
