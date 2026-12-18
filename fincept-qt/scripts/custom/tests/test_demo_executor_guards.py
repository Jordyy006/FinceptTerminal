#!/usr/bin/env python3
"""FQI-002-11 Lot B: demo executor guards on a fake MT5 (no live calls).

Covers: simulation-by-default, explicit env confirmation, demo
trade_mode vs package constant, login/server/symbol whitelists from
environment (empty = refuse), kill switch, level coherence, stops/
freeze level, tick recency, spread cap, sizing refusal, daily-loss
gate, position caps, intent idempotency, retcode behavior table,
close ownership. All sends are recorded by the fake; nothing real.
"""

import json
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

import demo_executor as ex  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(name)


class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0  # this package build: DEMO=0, REAL=2

    def __init__(self, trade_mode=0, deals=(), positions=(), orders=(),
                 retcode=10009, bid=2991.0, ask=2991.62, tick_time=None,
                 stops_level=0, freeze_level=0, login="123456",
                 server="DemoSrv"):
        self.sent = []
        self.retcode = retcode
        self._acc = SimpleNamespace(trade_mode=trade_mode, login=login,
                                    server=server, balance=10000.0,
                                    equity=10000.0)
        self._deals = deals
        self._positions = list(positions)
        self._orders = list(orders)
        self._bid, self._ask = bid, ask
        self._tick_time = time.time() if tick_time is None else tick_time
        self._stops, self._freeze = stops_level, freeze_level

    def account_info(self):
        return self._acc

    def terminal_info(self):
        return SimpleNamespace(connected=True, trade_allowed=True)

    def symbol_info(self, symbol):
        return SimpleNamespace(point=0.01, trade_tick_size=0.01,
                               trade_tick_value=0.01, volume_min=0.01,
                               volume_step=0.01, volume_max=50.0,
                               filling_mode=2,  # IOC bitmask only
                               stops_level=self._stops,
                               freeze_level=self._freeze)

    def symbol_info_tick(self, symbol):
        return SimpleNamespace(bid=self._bid, ask=self._ask, time=self._tick_time)

    def history_deals_get(self, *args):
        return self._deals

    def positions_get(self, ticket=None):
        if ticket is None:
            return tuple(self._positions)
        return tuple(p for p in self._positions if p.ticket == ticket)

    def orders_get(self):
        return tuple(self._orders)

    def order_send(self, req):
        self.sent.append(req)
        return SimpleNamespace(retcode=self.retcode, order=777, deal=888)


KW = dict(symbol="Volatility 75 (1s) Index", side=+1, stop=2975.7,
          target=3023.4, capital_allocated=1000.0, risk_pct=0.25,
          intent_id="test-001")
BASE_ENV = {
    "FINCEPT_DEMO_EXEC_CONFIRM": "1",
    "FINCEPT_DEMO_ALLOWED_LOGINS": "123456",
    "FINCEPT_DEMO_ALLOWED_SERVERS": "DemoSrv",
    "FINCEPT_DEMO_ALLOWED_SYMBOLS": "Volatility 75 (1s) Index",
}


@contextmanager
def env(**overrides):
    saved = {k: os.environ.get(k) for k in BASE_ENV}
    saved.update({k: os.environ.get(k) for k in overrides})
    os.environ.update(BASE_ENV)
    for k, v in overrides.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def expect_refusal(name, fn):
    try:
        fn()
    except ex.Refusal as exc:
        check(name, True, str(exc))
        return
    check(name, False, "no Refusal raised")


with tempfile.TemporaryDirectory() as td:
    journal = Path(td) / "demo.jsonl"
    kill = Path(td) / "KILL_SWITCH"

    # Simulation is the default: no env confirmation -> no send.
    with env(FINCEPT_DEMO_EXEC_CONFIRM=None):
        fake = FakeMT5()
        r = ex.execute_demo(fake, confirm_demo=True, journal_path=journal, **KW)
        check("simulation by default (env confirm missing)",
              r.get("simulation") is True and fake.sent == [])

    with env():
        fake = FakeMT5()
        r = ex.execute_demo(fake, confirm_demo=False, journal_path=journal, **KW)
        check("simulation without --confirm-demo flag",
              r.get("simulation") is True and fake.sent == [])

        fake = FakeMT5(trade_mode=2)
        expect_refusal("refuses REAL account (trade_mode=2)",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal, **KW))
        check("nothing sent on real account", fake.sent == [])

        fake = FakeMT5(login="999999")
        expect_refusal("refuses login outside whitelist",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal, **KW))
        fake = FakeMT5(server="OtherSrv")
        expect_refusal("refuses server outside whitelist",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal, **KW))
        fake = FakeMT5()
        expect_refusal("refuses symbol outside whitelist",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal,
                                               **{**KW, "symbol": "EURUSD"}))

    with env(FINCEPT_DEMO_ALLOWED_LOGINS=""):
        expect_refusal("empty whitelist refuses (fail-closed)",
                       lambda: ex.execute_demo(FakeMT5(), confirm_demo=True,
                                               journal_path=journal, **KW))

    with env():
        kill.write_text("stop")
        fake = FakeMT5()
        expect_refusal("kill switch file blocks send",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill, **KW))
        kill.unlink()
        fake = FakeMT5()
        expect_refusal("incoherent stop (above entry, long)",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill,
                                               **{**KW, "stop": 3000.0}))
        check("nothing sent on incoherent levels", fake.sent == [])
        fake = FakeMT5(stops_level=2000)
        expect_refusal("stops_level guard refuses tight levels",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill, **KW))
        fake = FakeMT5(tick_time=time.time() - 3600)
        expect_refusal("stale tick refused",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill, **KW))
        fake = FakeMT5(bid=2991.0, ask=2991.0 + 600.0)
        expect_refusal("spread cap refused",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill,
                                               max_spread_points=100, **KW))
        expect_refusal("sizing refusal propagates (tiny capital)",
                       lambda: ex.execute_demo(FakeMT5(), confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill,
                                               **{**KW, "capital_allocated": 10.0}))
        loss_deal = SimpleNamespace(magic=ex.MAGIC, entry=1, profit=-300.0,
                                    commission=0.0, swap=0.0)
        expect_refusal("daily loss limit breached (allocated basis)",
                       lambda: ex.execute_demo(FakeMT5(deals=(loss_deal,)),
                                               confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill, **KW))
        same_sym = SimpleNamespace(ticket=1, symbol=KW["symbol"], type=0,
                                   volume=0.1, magic=ex.MAGIC, comment="FQI2-prev")
        expect_refusal("one position per symbol enforced",
                       lambda: ex.execute_demo(FakeMT5(positions=(same_sym,)),
                                               confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill, **KW))
        dup = SimpleNamespace(ticket=2, symbol="EURUSD", type=0, volume=0.1,
                              magic=ex.MAGIC, comment=f"FQI2-{KW['intent_id']}")
        fake = FakeMT5(positions=(dup,))
        expect_refusal("idempotency: intent already sent",
                       lambda: ex.execute_demo(fake, confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill,
                                               max_positions=5, **KW))
        check("idempotency refusal sent nothing", fake.sent == [])
        expect_refusal("missing intent-id on real send refused",
                       lambda: ex.execute_demo(FakeMT5(), confirm_demo=True,
                                               journal_path=journal,
                                               kill_switch_path=kill,
                                               **{**KW, "intent_id": None}))

        fake = FakeMT5()
        result = ex.execute_demo(fake, confirm_demo=True, journal_path=journal,
                                 kill_switch_path=kill, **KW)
        check("happy path sends exactly one demo order",
              result["ok"] and len(fake.sent) == 1 and not result.get("simulation"))
        req = fake.sent[0]
        check("request carries magic, intent comment, SL/TP, BUY",
              req["magic"] == ex.MAGIC and req["comment"] == "FQI2-test-001"
              and req["type"] == 0 and req["sl"] == KW["stop"]
              and req["tp"] == KW["target"])
        check("filling IOC for IOC-only symbol", req["type_filling"] == 1)
        check("volume from allocated sizing ($2.50 / $16.62 per lot)",
              abs(req["volume"] - 0.15) < 1e-9, f"volume={req['volume']}")
        phases = [json.loads(l)["phase"] for l in journal.read_text().splitlines() if l.strip()]
        pair = ("intent" in phases and "result" in phases
                and phases.index("result") == phases.index("intent") + 1)
        check("intent journaled immediately before result", pair, str(phases))

        for code in (10010, 10004, 10006, 10016, 10017, 10018, 10019, 10030):
            fake = FakeMT5(retcode=code)
            r = ex.execute_demo(fake, confirm_demo=True, journal_path=journal,
                                kill_switch_path=kill, **KW)
            check(f"retcode {code}: single attempt, behavior recorded",
                  (not r["ok"]) and len(fake.sent) == 1 and bool(r.get("behavior")),
                  r.get("behavior", "")[:60])

        pos = SimpleNamespace(ticket=777, symbol=KW["symbol"], type=0,
                              volume=0.15, magic=ex.MAGIC, comment="FQI2-test-001")
        fake = FakeMT5(positions=(pos,))
        closed = ex.close_by_ticket(fake, 777, confirm_demo=True,
                                    journal_path=journal, kill_switch_path=kill)
        check("close by ticket (own magic) sends opposite",
              closed["ok"] and fake.sent[0]["type"] == 1
              and fake.sent[0]["position"] == 777)
        foreign = SimpleNamespace(ticket=778, symbol=KW["symbol"], type=0,
                                  volume=0.15, magic=999, comment="other")
        expect_refusal("close refuses foreign-magic position",
                       lambda: ex.close_by_ticket(FakeMT5(positions=(foreign,)), 778,
                                                  confirm_demo=True,
                                                  journal_path=journal,
                                                  kill_switch_path=kill))

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
