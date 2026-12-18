#!/usr/bin/env python3
"""FQI-002-10 Lot D: demo executor guards on a fake MT5 (no live calls)."""

import json
import sys
import tempfile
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

    def __init__(self, trade_mode=0, deals=(), positions=()):
        self.sent = []
        self._acc = SimpleNamespace(trade_mode=trade_mode, balance=10000.0,
                                    equity=10000.0)
        self._deals = deals
        self._positions = positions

    def account_info(self):
        return self._acc

    def terminal_info(self):
        return SimpleNamespace(connected=True, trade_allowed=True)

    def symbol_info(self, symbol):
        return SimpleNamespace(point=0.01, trade_tick_size=0.01,
                               trade_tick_value=0.01, volume_min=0.01,
                               volume_step=0.01, volume_max=50.0,
                               filling_mode=2)

    def symbol_info_tick(self, symbol):
        return SimpleNamespace(bid=2991.0, ask=2991.62)

    def history_deals_get(self, *args):
        return self._deals

    def positions_get(self, ticket=None):
        return [p for p in self._positions if ticket is None or p.ticket == ticket]

    def order_send(self, req):
        self.sent.append(req)
        return SimpleNamespace(retcode=10009, order=777, deal=888)


KW = dict(symbol="Volatility 75 (1s) Index", side=+1, stop=2975.7,
          target=3023.4, capital_allocated=1000.0, risk_pct=0.25)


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

    fake = FakeMT5()
    expect_refusal("refuses without --confirm-demo",
                   lambda: ex.execute_demo(fake, confirm_demo=False,
                                           journal_path=journal, **KW))
    check("nothing sent without confirm", fake.sent == [])

    fake = FakeMT5(trade_mode=2)
    expect_refusal("refuses REAL account (trade_mode=2)",
                   lambda: ex.execute_demo(fake, confirm_demo=True,
                                           journal_path=journal, **KW))
    check("nothing sent on real account", fake.sent == [])

    kill.write_text("stop")
    fake = FakeMT5()
    expect_refusal("refuses when kill switch present",
                   lambda: ex.execute_demo(fake, confirm_demo=True,
                                           journal_path=journal,
                                           kill_switch_path=kill, **KW))
    kill.unlink()

    fake = FakeMT5()
    expect_refusal("refuses incoherent stop (above entry, long)",
                   lambda: ex.execute_demo(fake, confirm_demo=True,
                                           journal_path=journal,
                                           kill_switch_path=kill,
                                           **{**KW, "stop": 3000.0}))
    check("nothing sent on incoherent levels", fake.sent == [])

    fake = FakeMT5()
    expect_refusal("refuses when min volume busts the risk budget",
                   lambda: ex.execute_demo(fake, confirm_demo=True,
                                           journal_path=journal,
                                           kill_switch_path=kill,
                                           **{**KW, "capital_allocated": 10.0}))
    check("nothing sent on sizing refusal", fake.sent == [])

    loss_deal = SimpleNamespace(magic=ex.MAGIC, entry=1, profit=-300.0,
                                commission=0.0, swap=0.0)
    fake = FakeMT5(deals=(loss_deal,))
    expect_refusal("refuses after daily loss limit on allocated capital",
                   lambda: ex.execute_demo(fake, confirm_demo=True,
                                           journal_path=journal,
                                           kill_switch_path=kill, **KW))
    check("nothing sent after loss breach", fake.sent == [])

    fake = FakeMT5()
    result = ex.execute_demo(fake, confirm_demo=True, journal_path=journal,
                             kill_switch_path=kill, **KW)
    check("happy path sends exactly one demo order",
          result["ok"] and len(fake.sent) == 1)
    req = fake.sent[0]
    check("request carries magic, SL/TP and BUY type",
          req["magic"] == ex.MAGIC and req["type"] == 0
          and req["sl"] == KW["stop"] and req["tp"] == KW["target"])
    check("filling mode IOC for bitmask-excluding-FOK symbol (fake mode=2)",
          req["type_filling"] == 1, f"type_filling={req.get('type_filling')}")
    check("volume from allocated-capital sizing (0.25% of 1000, risk 15.92)",
          abs(req["volume"] - 0.15) < 1e-9, f"volume={req['volume']}")
    phases = [json.loads(l)["phase"] for l in journal.read_text().splitlines() if l.strip()]
    check("intent journaled before result", phases[:2] == ["intent", "result"],
          str(phases))

    pos = SimpleNamespace(ticket=777, symbol=KW["symbol"], type=0, volume=0.15)
    fake = FakeMT5(positions=(pos,))
    closed = ex.close_by_ticket(fake, 777, confirm_demo=True,
                                journal_path=journal, kill_switch_path=kill)
    check("close by ticket sends opposite order", closed["ok"]
          and fake.sent[0]["type"] == 1 and fake.sent[0]["position"] == 777)
    expect_refusal("close unknown ticket refused",
                   lambda: ex.close_by_ticket(FakeMT5(), 999, confirm_demo=True,
                                              journal_path=journal,
                                              kill_switch_path=kill))

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
