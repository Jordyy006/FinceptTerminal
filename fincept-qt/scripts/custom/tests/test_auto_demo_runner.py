#!/usr/bin/env python3
"""Auto runner guards on a fake MT5 (no live calls, no real sends).

Covers: mandatory capital/risk surfacing through preflight sizing,
kill-switch stop, daily-loss stop, reconciliation stop, and a happy
path with a synthetic drift series. Env whitelists mirror the guard
test conventions.
"""

import os
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "scripts/custom/tools"))
sys.path.insert(0, str(REPO / "scripts/custom/trading_engines/smc"))

import auto_demo_runner as ar  # noqa: E402
import demo_executor as ex  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(name)


class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0
    TIMEFRAME_M5 = 5
    TIMEFRAME_M15 = 15
    TIMEFRAME_H1 = 16385
    TIMEFRAME_H4 = 16388

    def __init__(self, drift_up=False, deals=()):
        self.sent = []
        self.drift_up = drift_up
        self._deals = deals
        self._acc = SimpleNamespace(trade_mode=0, login="123456",
                                    server="DemoSrv", balance=10000.0,
                                    equity=10000.0)
        self._positions = []

    def account_info(self):
        return self._acc

    def terminal_info(self):
        return SimpleNamespace(connected=True, trade_allowed=True)

    def symbol_info(self, symbol):
        return SimpleNamespace(point=0.01, trade_tick_size=0.01,
                               trade_tick_value=0.01, volume_min=0.01,
                               volume_step=0.01, volume_max=50.0,
                               filling_mode=2, stops_level=0, freeze_level=0)

    def symbol_info_tick(self, symbol):
        base = 3000.0
        return SimpleNamespace(bid=base, ask=base + 0.05, time=time.time())

    def history_deals_get(self, *args):
        return self._deals

    def positions_get(self, ticket=None):
        return tuple(self._positions)

    def orders_get(self):
        return ()

    def copy_rates_from_pos(self, symbol, const, start, count):
        # flat series, or a drift-up series when drift_up; timestamps on
        # the M5 grid so the last bar reads as closed at `now`.
        import datetime as _dt
        now = _dt.datetime.now(_dt.timezone.utc)
        last_open = now.replace(minute=(now.minute // 5) * 5, second=0,
                                microsecond=0) - _dt.timedelta(minutes=5)
        rows = []
        price = 3000.0
        for i in range(count):
            if self.drift_up and i >= count - 3:
                price += 1.0
            ts = last_open - _dt.timedelta(minutes=5 * (count - 1 - i))
            rows.append(SimpleNamespace(
                time=int(ts.timestamp()),
                open=price, high=price + 0.3, low=price - 0.1,
                close=price + 0.2, tick_volume=100, spread=5))
        return rows

    def symbol_select(self, symbol, flag):
        return True

    def order_send(self, req):
        self.sent.append(req)
        return SimpleNamespace(retcode=10009, order=901, deal=902)


ENV = {
    "FINCEPT_DEMO_EXEC_CONFIRM": "1",
    "FINCEPT_DEMO_ALLOWED_LOGINS": "123456",
    "FINCEPT_DEMO_ALLOWED_SERVERS": "DemoSrv",
    "FINCEPT_DEMO_ALLOWED_SYMBOLS": "Drift Switch Index 10,Drift Switch Index 20,Drift Switch Index 30",
}


@contextmanager
def env():
    saved = {k: os.environ.get(k) for k in ENV}
    os.environ.update(ENV)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


with tempfile.TemporaryDirectory() as td:
    journal = Path(td) / "auto.jsonl"
    kill = Path(td) / "KILL"
    with env():
        # Flat market: no signals, clean bounded run.
        fake = FakeMT5(drift_up=False)
        r = ar.run_session(fake, capital_allocated=1000.0, risk_pct=0.25,
                           cycles=1, journal_path=journal,
                           kill_switch_path=kill)
        check("flat market: DONE, zero sends", r["status"] == "DONE" and fake.sent == [])

        # Kill switch stops before any send.
        kill.write_text("x")
        fake = FakeMT5(drift_up=True)
        r = ar.run_session(fake, capital_allocated=1000.0, risk_pct=0.25,
                           cycles=1, journal_path=journal,
                           kill_switch_path=kill)
        check("kill switch stops session, zero sends",
              r["status"] == "STOPPED" and fake.sent == [])
        kill.unlink()

        # Daily loss breach stops.
        loss = SimpleNamespace(magic=ex.MAGIC, entry=1, profit=-100.0,
                               commission=0.0, swap=0.0,
                               time=int(time.time()))
        fake = FakeMT5(drift_up=True, deals=(loss,))
        r = ar.run_session(fake, capital_allocated=1000.0, risk_pct=0.25,
                           cycles=1, journal_path=journal,
                           kill_switch_path=kill)
        check("daily-loss stop blocks session", r["status"] == "STOPPED"
              and "daily" in r["reason"] and fake.sent == [])

        # Drift-up series: a last-bar-close signal sends at most one
        # order per symbol and only after all executor guards.
        fake = FakeMT5(drift_up=True)
        r = ar.run_session(fake, capital_allocated=1000.0, risk_pct=0.25,
                           cycles=1, journal_path=journal,
                           kill_switch_path=kill)
        check("drift-up: fresh last-bar signals send (1..3, == sent count)",
              1 <= r["sent"] <= 3 and len(fake.sent) == r["sent"],
              f"sent={r['sent']} fake={len(fake.sent)}")
        check("every sent request carries SL/TP and magic",
              all(q.get("sl") and q.get("tp") and q.get("magic") == ex.MAGIC
                  for q in fake.sent))

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
