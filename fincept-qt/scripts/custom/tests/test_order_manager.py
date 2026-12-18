#!/usr/bin/env python3
"""FQI-002-11 Lot D: order-manager state machine + PnL register guards."""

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
import order_manager as om  # noqa: E402
import system_pnl as sp  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(name)


class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0

    def __init__(self, retcode=10009, positions=(), orders=(), deals=()):
        self.sent = []
        self.retcode = retcode
        self._positions = list(positions)
        self._orders = list(orders)
        self._deals = deals
        self._acc = SimpleNamespace(trade_mode=0, login="123456",
                                    server="DemoSrv", balance=10000.0,
                                    equity=10000.0)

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
        return SimpleNamespace(bid=2991.0, ask=2991.62, time=time.time())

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
        return SimpleNamespace(retcode=self.retcode, order=501, deal=601)


ENV = {
    "FINCEPT_DEMO_EXEC_CONFIRM": "1",
    "FINCEPT_DEMO_ALLOWED_LOGINS": "123456",
    "FINCEPT_DEMO_ALLOWED_SERVERS": "DemoSrv",
    "FINCEPT_DEMO_ALLOWED_SYMBOLS": "Volatility 75 (1s) Index",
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


INTENT = {"symbol": "Volatility 75 (1s) Index", "side": +1, "stop": 2975.7,
          "target": 3023.4, "capital_allocated": 1000.0, "risk_pct": 0.25}

# --- system_pnl pure register ---
d_in = SimpleNamespace(magic=ex.MAGIC, entry=0, profit=999.0, commission=0.0, swap=0.0, time=1)
d_out1 = SimpleNamespace(magic=ex.MAGIC, entry=1, profit=10.0, commission=-0.1, swap=0.05, time=2)
d_out2 = SimpleNamespace(magic=ex.MAGIC, entry=1, profit=-4.0, commission=-0.1, swap=0.0, time=3)
d_other = SimpleNamespace(magic=42, entry=1, profit=500.0, commission=0.0, swap=0.0, time=4)
deals = (d_in, d_out2, d_other, d_out1)
check("realized PnL ignores IN and foreign-magic deals",
      abs(sp.realized_pnl(deals) - 5.85) < 1e-9)
check("curve accumulates OUT deals in time order",
      sp.pnl_curve(deals)[-1][1] == 5.85 and len(sp.pnl_curve(deals)) == 2)
check("max drawdown from peak 9.95 to 5.85 = -4.10",
      abs(sp.max_drawdown(deals) - (-4.10)) < 1e-9)
ok, reason = sp.stop_state(pnl_today=-19.0, pnl_cumulative=0.0,
                           capital_allocated=1000.0, equity=10000.0)
check("daily stop_state allows -1.9% of allocated", ok)
ok, reason = sp.stop_state(pnl_today=-21.0, pnl_cumulative=0.0,
                           capital_allocated=1000.0, equity=10000.0)
check("daily stop_state blocks at -2.1% (reason cites allocated)", not ok and "daily" in reason)
ok, reason = sp.stop_state(pnl_today=0.0, pnl_cumulative=-101.0,
                           capital_allocated=1000.0, equity=10000.0)
check("cumulative stop at -10% of allocated", not ok and "cumulative" in reason)

with tempfile.TemporaryDirectory() as td:
    journal = Path(td) / "om.jsonl"
    with env():
        fake = FakeMT5()
        mgr = om.OrderManager(journal, mt5=fake)
        mgr.plan("t-001", INTENT)
        try:
            mgr.submit("t-001", confirm_demo=True)
            check("submit from intention refused", False)
        except om.OMRefusal:
            check("submit from intention refused", True)
        check("refused submit sent nothing", fake.sent == [])
        mgr.validate("t-001", equity=10000.0)
        result = mgr.submit("t-001", confirm_demo=True)
        check("happy path: validated -> sent -> confirmed in one send",
              result["ok"] and len(fake.sent) == 1
              and mgr.intents["t-001"]["state"] == "confirmed")
        check("executor comment carries the intent id",
              fake.sent[0]["comment"] == "FQI2-t-001")

        # Restart recovery: a fresh manager replays journal + broker state.
        mgr2 = om.OrderManager(journal, mt5=fake)
        check("restart replays confirmed state",
              mgr2.intents["t-001"]["state"] == "confirmed")

        # Veto hook: validator may only block.
        mgr.plan("t-002", INTENT)
        mgr.validate("t-002", veto=lambda intent: (False, "validator CAUTION"),
                     equity=10000.0)
        check("veto transitions to rejected with reason",
              mgr.intents["t-002"]["state"] == "rejected"
              and "veto" in str(mgr.intents["t-002"]["history"]))

        # Partial fill maps to partial, never resends.
        fake_p = FakeMT5(retcode=10010)
        mgr_p = om.OrderManager(Path(td) / "om2.jsonl", mt5=fake_p)
        mgr_p.plan("t-003", INTENT)
        mgr_p.validate("t-003", equity=10000.0)
        mgr_p.submit("t-003", confirm_demo=True)
        check("retcode 10010 -> partial, exactly one send",
              mgr_p.intents["t-003"]["state"] == "partial" and len(fake_p.sent) == 1)

        # sent without result (simulated crash) -> expired, never resent.
        crash_journal = Path(td) / "om3.jsonl"
        mgr3 = om.OrderManager(crash_journal, mt5=FakeMT5())
        mgr3.plan("t-004", INTENT)
        mgr3.validate("t-004", equity=10000.0)
        mgr3._transition("t-004", "sent")  # simulate crash after send journaling begins
        mgr4 = om.OrderManager(crash_journal, mt5=FakeMT5())
        mgr4.expire_stale("t-004")
        check("sent-without-result expires on recovery (no resend)",
              mgr4.intents["t-004"]["state"] == "expired")

        # Reconciliation: ghost position (broker, no journal intent).
        ghost = SimpleNamespace(ticket=999, symbol=INTENT["symbol"], type=0,
                                volume=0.1, magic=ex.MAGIC, comment="FQI2-ghost")
        mgr_g = om.OrderManager(Path(td) / "om4.jsonl", mt5=FakeMT5(positions=(ghost,)))
        rec = mgr_g.reconcile()
        check("reconcile flags ghost position by magic",
              not rec["ok"] and any("ghost" in p for p in rec["problems"]),
              str(rec["problems"]))

        # Close through the manager records the transition.
        pos = SimpleNamespace(ticket=501, symbol=INTENT["symbol"], type=0,
                              volume=0.15, magic=ex.MAGIC, comment="FQI2-t-001")
        fake_c = FakeMT5(positions=(pos,))
        mgr_c = om.OrderManager(journal, mt5=fake_c)
        out = mgr_c.close("t-001", 501, confirm_demo=True)
        check("manager close transitions confirmed -> closed",
              out["ok"] and mgr_c.intents["t-001"]["state"] == "closed")

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
