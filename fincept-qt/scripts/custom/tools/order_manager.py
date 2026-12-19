#!/usr/bin/env python3
"""Order manager state machine around the guarded demo executor.

States: intention -> validated -> sent -> confirmed | partial |
rejected | expired -> closed. Transitions are journaled (append-only
JSONL, same file the executor uses) and replayed on load, so a restart
recovers state from the journal + the broker (magic-filtered), never
from process memory. The manager NEVER resends: an intent in `sent`
without a result is `expired` until a human reconciles it via
positions/orders lookup by magic+intent comment.

The executor remains the only caller of order_send. The manager adds:
  - veto hook (validator/agent may only VETO, never initiate);
  - allocated-capital stop state (system_pnl) before validation;
  - reconciliation: ghost positions (broker without journal) and
    journal-confirmed orders missing at the broker are reported.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
TOOLS = HERE.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import demo_executor as ex  # noqa: E402
import risk_sizing  # noqa: E402
import system_pnl as sp  # noqa: E402

MAGIC = ex.MAGIC
TRANSITIONS = {
    "intention": {"validated", "rejected"},
    "validated": {"sent", "rejected"},
    "sent": {"confirmed", "partial", "rejected", "expired"},
    "confirmed": {"closed"},
    "partial": {"closed"},
    "rejected": set(),
    "expired": {"closed"},
    "closed": set(),
}


class OMRefusal(Exception):
    pass


class OrderManager:
    def __init__(self, journal_path, mt5=None):
        self.journal_path = Path(journal_path)
        self.mt5 = mt5
        self.intents = {}
        self._load()

    # ---------- journal ----------
    def _append(self, entry):
        ex.journal(self.journal_path, entry)

    def _load(self):
        self.intents = {}
        if not self.journal_path.exists():
            return
        for line in self.journal_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            self._replay(rec)

    def _replay(self, rec):
        phase = rec.get("phase", "")
        if phase == "om_plan":
            iid = rec["intent_id"]
            self.intents[iid] = {"state": "intention", "intent": rec["intent"]}
        elif phase == "om_transition":
            iid = rec["intent_id"]
            if iid in self.intents:
                self.intents[iid]["state"] = rec["to"]
                self.intents[iid].setdefault("history", []).append(rec)
        elif phase == "result":
            # Executor result sandwiched between its intent entry and the
            # OM transition: bind to the intent currently in `sent` state
            # (journal order is the source of truth, never resend).
            sent = [iid for iid, r in self.intents.items() if r["state"] == "sent"]
            if sent:
                iid = sent[-1]
                to = "confirmed" if rec.get("ok") else (
                    "partial" if rec.get("retcode") == 10010 else "rejected")
                self.intents[iid]["state"] = to
                self.intents[iid]["result"] = rec

    def _transition(self, intent_id, to, extra=None):
        cur = self.intents[intent_id]["state"]
        if to not in TRANSITIONS.get(cur, set()):
            raise OMRefusal(f"illegal transition {cur} -> {to} for {intent_id}")
        entry = {"phase": "om_transition", "intent_id": intent_id,
                 "from": cur, "to": to}
        if extra:
            entry.update(extra)
        self._append(entry)
        self.intents[intent_id]["state"] = to
        self.intents[intent_id].setdefault("history", []).append(entry)

    # ---------- lifecycle ----------
    def plan(self, intent_id, intent):
        if intent_id in self.intents:
            raise OMRefusal(f"intent {intent_id} already planned (idempotent)")
        self._append({"phase": "om_plan", "intent_id": intent_id, "intent": intent})
        self.intents[intent_id] = {"state": "intention", "intent": intent}
        return self.intents[intent_id]

    def validate(self, intent_id, veto=None, pnl_today=0.0, pnl_cumulative=0.0,
                 capital_allocated=1000.0, equity=0.0):
        if self.intents[intent_id]["state"] != "intention":
            raise OMRefusal("validate requires intention state")
        if veto is not None:
            allowed, reason = veto(self.intents[intent_id]["intent"])
            if not allowed:
                self._transition(intent_id, "rejected", {"reason": f"veto: {reason}"})
                return self.intents[intent_id]
        allowed, reason = sp.stop_state(
            pnl_today=pnl_today, pnl_cumulative=pnl_cumulative,
            capital_allocated=capital_allocated, equity=equity or capital_allocated)
        if not allowed:
            self._transition(intent_id, "rejected", {"reason": reason})
            return self.intents[intent_id]
        self._transition(intent_id, "validated")
        return self.intents[intent_id]

    def submit(self, intent_id, *, mt5=None, confirm_demo=False,
               kill_switch_path=None):
        rec_ = self.intents[intent_id]
        if rec_["state"] != "validated":
            raise OMRefusal(f"submit requires validated state (is {rec_['state']}); "
                            "never resend from another state")
        mt5 = mt5 or self.mt5
        if mt5 is None:
            raise OMRefusal("no MT5 module bound")
        intent = rec_["intent"]
        self._transition(intent_id, "sent")
        try:
            result = ex.execute_demo(
                mt5, symbol=intent["symbol"], side=intent["side"],
                stop=intent["stop"], target=intent["target"],
                capital_allocated=intent.get("capital_allocated", 1000.0),
                risk_pct=intent.get("risk_pct", 0.25),
                confirm_demo=confirm_demo, intent_id=intent_id,
                journal_path=self.journal_path,
                kill_switch_path=kill_switch_path)
        except ex.Refusal as exc:
            self._transition(intent_id, "rejected", {"reason": str(exc)})
            raise
        to = "confirmed" if result.get("ok") else (
            "partial" if result.get("retcode") == 10010 else "rejected")
        self._transition(intent_id, to,
                         {"retcode": result.get("retcode"),
                          "order": result.get("order")})
        rec_["result"] = result
        return result

    def expire_stale(self, intent_id, mt5=None):
        """sent without result after a restart -> expired (never resend)."""
        if self.intents[intent_id]["state"] == "sent":
            self._transition(intent_id, "expired",
                             {"reason": "no broker result in journal after restart"})
        return self.intents[intent_id]

    def close(self, intent_id, ticket, *, mt5=None, confirm_demo=False,
              kill_switch_path=None):
        rec_ = self.intents[intent_id]
        mt5 = mt5 or self.mt5
        result = ex.close_by_ticket(
            mt5, ticket, confirm_demo=confirm_demo,
            journal_path=self.journal_path, kill_switch_path=kill_switch_path)
        if result.get("ok"):
            self._transition(intent_id, "closed", {"ticket": ticket})
        return result

    # ---------- reconciliation ----------
    def reconcile(self, mt5=None):
        mt5 = mt5 or self.mt5
        if mt5 is None:
            raise OMRefusal("no MT5 module bound")
        problems = []
        try:
            positions = mt5.positions_get() or ()
            orders = mt5.orders_get() or ()
        except Exception as exc:
            return {"ok": False, "problems": [f"broker query failed: {exc}"],
                    "open_system_positions": 0}
        live_comments = {str(getattr(p, "comment", "")) for p in positions} \
            | {str(getattr(o, "comment", "")) for o in orders}
        for p in positions:
            if int(getattr(p, "magic", -1)) == MAGIC and \
                    not any(iid in str(getattr(p, "comment", ""))
                            for iid in self.intents):
                problems.append(f"ghost position ticket={getattr(p, 'ticket', '?')} "
                                f"symbol={getattr(p, 'symbol', '?')} not in journal")
        for iid, rec_ in self.intents.items():
            if rec_["state"] in ("confirmed", "partial", "sent"):
                if not any(iid in c for c in live_comments):
                    problems.append(f"journal state={rec_['state']} but no live "
                                    f"position/order for intent {iid}")
        return {"ok": not problems, "problems": problems,
                "open_system_positions": len(
                    [p for p in positions if int(getattr(p, "magic", -1)) == MAGIC])}


def main(argv=None) -> int:
    """Manual CLI: plan/validate/submit/close/reconcile/status per intent."""
    import argparse
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("verb", choices=["plan", "validate", "submit", "close",
                                     "reconcile", "status"])
    ap.add_argument("--intent-id", default=None)
    ap.add_argument("--symbol", default=None)
    ap.add_argument("--side", choices=["buy", "sell"], default=None)
    ap.add_argument("--stop", type=float, default=None)
    ap.add_argument("--target", type=float, default=None)
    ap.add_argument("--capital-allocated", type=float, required=True)
    ap.add_argument("--risk-pct", type=float, required=True)
    ap.add_argument("--equity", type=float, default=0.0)
    ap.add_argument("--ticket", type=int, default=None)
    ap.add_argument("--confirm-demo", action="store_true")
    ap.add_argument("--journal", default=None)
    ap.add_argument("--kill-switch", default=None)
    ap.add_argument("--terminal-path", default=None)
    a = ap.parse_args(argv)
    if a.verb in ("submit", "close") and a.confirm_demo:
        if input("Type DEMO to confirm demo execution: ").strip() != "DEMO":
            print(json.dumps({"status": "REFUSED",
                              "reason": "confirmation phrase mismatch"}))
            return 2
    journal_path = a.journal or os.environ.get("FINCEPT_DEMO_JOURNAL")
    if not journal_path:
        print(json.dumps({"status": "REFUSED",
                          "reason": "journal path required (env FINCEPT_DEMO_JOURNAL)"}))
        return 2
    mt5 = None
    if a.verb in ("submit", "close", "reconcile"):
        import MetaTrader5 as mt5mod
        mt5 = mt5mod
        _path = a.terminal_path or os.environ.get("FINCEPT_MT5_TERMINAL_PATH")
        if not _path:
            print(json.dumps({"status": "REFUSED",
                              "reason": "terminal path required (--terminal-path or env)"}))
            return 2
        if not mt5.initialize(path=_path):
            print(json.dumps({"status": "REFUSED",
                              "reason": f"initialize failed: {mt5.last_error()}"}))
            return 2
    try:
        mgr = OrderManager(journal_path, mt5=mt5)
        if a.verb == "plan":
            intent = {"symbol": a.symbol, "side": +1 if a.side == "buy" else -1,
                      "stop": a.stop, "target": a.target,
                      "capital_allocated": a.capital_allocated,
                      "risk_pct": a.risk_pct}
            if None in (a.symbol, a.side, a.stop, a.target, ):
                raise OMRefusal("plan requires --symbol/--side/--stop/--target")
            mgr.plan(a.intent_id, intent)
            out = {"status": "PLANNED", "intent_id": a.intent_id}
        elif a.verb == "validate":
            mgr.validate(a.intent_id, capital_allocated=a.capital_allocated,
                         equity=a.equity or a.capital_allocated)
            out = {"status": mgr.intents[a.intent_id]["state"]}
        elif a.verb == "submit":
            out = mgr.submit(a.intent_id, confirm_demo=a.confirm_demo,
                             kill_switch_path=a.kill_switch)
        elif a.verb == "close":
            out = mgr.close(a.intent_id, a.ticket, confirm_demo=a.confirm_demo,
                            kill_switch_path=a.kill_switch)
        elif a.verb == "reconcile":
            out = mgr.reconcile()
        else:
            out = {"intents": {k: v["state"] for k, v in mgr.intents.items()}}
        print(json.dumps(out, indent=1, default=str))
        return 0
    except (OMRefusal, ex.Refusal) as exc:
        print(json.dumps({"status": "REFUSED", "reason": str(exc)}))
        return 2
    finally:
        if mt5 is not None:
            mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
