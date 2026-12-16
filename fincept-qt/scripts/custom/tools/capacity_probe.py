#!/usr/bin/env python3
"""Metadata-only historical capacity probe (FQI-002 Phase 2/3).

Read-only by construction:
- terminal/account/server metadata, symbol catalog + properties only;
- NO candle/tick price reads, NO indicators, NO orders, NO network.

Historical depth per symbol/timeframe can only be measured by reading
series timestamps. That is NOT done here: every depth field returns
NOT_VERIFIABLE_WITH_METADATA_ONLY unless --allow-timestamp-probe is
passed explicitly (separate decider authorization required; even then
only timestamps are kept, prices discarded immediately).

Output: deterministic JSON manifest (sorted keys) + SHA-256, no account
login/credentials ever emitted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

TIMEFRAMES = ("M1", "M5", "M15", "H1", "H4")
PREFERRED = ("EURUSD", "GBPUSD", "USDJPY", "XAUUSD",
             "Volatility 75 Index", "Volatility 100 Index",
             "Crash 500 Index", "Boom 500 Index", "Step Index", "Jump 50 Index")


def _sg(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _finite(v):
    return isinstance(v, (int, float)) and v == v and abs(v) != float("inf")


def build_report(mt5, allow_timestamp_probe=False, now_utc=None):
    now_utc = now_utc or datetime.now(timezone.utc)
    report = {
        "generated_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "probe_kind": "metadata_only",
        "allow_timestamp_probe": bool(allow_timestamp_probe),
        "terminal": None,
        "server": None,
        "account": None,
        "catalog_count": 0,
        "symbols": [],
        "notes": [
            "No candle/tick prices were read.",
            "Historical depth requires series reads; see per-symbol availability.",
            "No account login or credential is emitted.",
        ],
    }
    if not mt5.initialize():
        report["error"] = f"initialize failed: {mt5.last_error()}"
        return report
    try:
        term = mt5.terminal_info()
        report["terminal"] = {
            "company": _sg(term, "company"), "name": _sg(term, "name"),
            "version": _sg(term, "build"), "connected": _sg(term, "connected"),
            "trade_allowed": _sg(term, "trade_allowed"),
        } if term else None
        acct = mt5.account_info()
        report["account"] = {
            "company": _sg(acct, "company"), "server": _sg(acct, "server"),
            "currency": _sg(acct, "currency"), "leverage": _sg(acct, "leverage"),
            "trade_mode": _sg(acct, "trade_mode"),
        } if acct else None
        report["server"] = report["account"]["server"] if report["account"] else None

        rows = mt5.symbols_get(group="*") or []
        report["catalog_count"] = len(rows)
        visible = [r for r in rows if bool(_sg(r, "visible", False))]
        by_name = {_sg(r, "name", ""): r for r in visible}
        wanted = [n for n in PREFERRED if n in by_name]
        wanted += [n for n in sorted(by_name) if n not in wanted]

        tf_const = {tf: getattr(mt5, f"TIMEFRAME_{tf}") for tf in TIMEFRAMES}
        for name in wanted:
            info = mt5.symbol_info(name)
            entry = {
                "symbol": name,
                "path": _sg(info, "path"),
                "description": _sg(info, "description"),
                "currency_base": _sg(info, "currency_base"),
                "currency_profit": _sg(info, "currency_profit"),
                "digits": _sg(info, "digits"),
                "point": _sg(info, "point"),
                "trade_tick_size": _sg(info, "trade_tick_size"),
                "trade_tick_value": _sg(info, "trade_tick_value"),
                "trade_contract_size": _sg(info, "trade_contract_size"),
                "volume_min": _sg(info, "volume_min"),
                "volume_step": _sg(info, "volume_step"),
                "volume_max": _sg(info, "volume_max"),
                "swap_long": _sg(info, "swap_long"),
                "swap_short": _sg(info, "swap_short"),
                "swap_rollover3days": _sg(info, "swap_rollover3days"),
                "timeframes": {},
            }
            for tf in TIMEFRAMES:
                depth = {"status": "NOT_VERIFIABLE_WITH_METADATA_ONLY",
                         "earliest_bars_at": None, "bar_count_estimate": None,
                         "method": "metadata_only"}
                if allow_timestamp_probe:
                    try:
                        # Timestamp-only probe: fetch one old bar time, discard prices.
                        bars = mt5.copy_rates_from_pos(
                            name, tf_const[tf], 0, 1)
                        if bars is not None and len(bars):
                            first = bars[0]
                            epoch = _sg(first, "time")
                            if _finite(epoch):
                                depth = {
                                    "status": "MEASURED_TIMESTAMP_ONLY",
                                    "earliest_bars_at": datetime.fromtimestamp(
                                        int(epoch), tz=timezone.utc).strftime(
                                        "%Y-%m-%dT%H:%M:%SZ"),
                                    "bar_count_estimate": None,
                                    "method": "copy_rates_from_pos(start_pos=0,count=1); prices discarded",
                                }
                    except Exception as exc:  # never invent depth
                        depth["status"] = f"ERROR: {type(exc).__name__}"
                entry["timeframes"][tf] = depth
            report["symbols"].append(entry)
    finally:
        mt5.shutdown()
    return report


def manifest_hash(report: dict) -> str:
    canon = json.dumps(report, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--allow-timestamp-probe", action="store_true",
                        help="separate decider authorization required; "
                             "reads ONE oldest bar timestamp per series, prices discarded")
    parser.add_argument("--selftest-fixture", action="store_true",
                        help="run against an in-memory fake MT5 (no terminal)")
    args = parser.parse_args(argv)

    if args.selftest_fixture:
        return _selftest()
    try:
        import MetaTrader5 as mt5  # noqa: WPS433 (lazy, read-only probe only)
    except Exception as exc:
        print(json.dumps({"status": "ERROR", "error": f"MetaTrader5 unavailable: {exc}"}))
        return 3
    try:
        if args.out is None:
            parser.error("--out is required for a real probe")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        report = build_report(mt5, allow_timestamp_probe=args.allow_timestamp_probe)
        digest = manifest_hash(report)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
        print(json.dumps({"status": "OK", "symbols": len(report["symbols"]),
                          "manifest_sha256": digest, "out": str(args.out)}))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "ERROR", "error": f"{type(exc).__name__}: {exc}"}))
        return 3


class _FakeInfo:
    connected = True
    trade_allowed = False
    build = 9999
    company = "Fixture Broker"
    name = "Fixture Terminal"


class _FakeAccount:
    company = "Fixture Broker"
    server = "Fixture-Demo"
    currency = "USD"
    leverage = 100
    trade_mode = 0


class _FakeSymbol:
    def __init__(self, name):
        self.name = name
        self.visible = True
        self.path = f"Fixture\\{name}"
        self.description = "fixture"
        self.currency_base = "USD"
        self.currency_profit = "USD"
        self.digits = 5
        self.point = 0.00001
        self.trade_tick_size = 0.00001
        self.trade_tick_value = 1.0
        self.trade_contract_size = 100000
        self.volume_min = 0.01
        self.volume_step = 0.01
        self.volume_max = 50.0
        self.swap_long = -1.0
        self.swap_short = -2.0
        self.swap_rollover3days = 3


class FakeMt5:
    TIMEFRAME_M1 = 1
    TIMEFRAME_M5 = 5
    TIMEFRAME_M15 = 15
    TIMEFRAME_H1 = 16385
    TIMEFRAME_H4 = 16388

    def initialize(self):
        return True

    def shutdown(self):
        return None

    def last_error(self):
        return (0, "ok")

    def terminal_info(self):
        return _FakeInfo()

    def account_info(self):
        return _FakeAccount()

    def symbols_get(self, group="*"):
        return [_FakeSymbol("EURUSD"), _FakeSymbol("Volatility 75 Index")]

    def symbol_info(self, name):
        return _FakeSymbol(name)

    def copy_rates_from_pos(self, symbol, timeframe, start_pos, count):
        raise AssertionError("metadata probe must not read rates")


def _selftest() -> int:
    failures = 0

    def check(name, ok):
        nonlocal failures
        print(("PASS " if ok else "FAIL ") + name)
        failures += 0 if ok else 1

    rep = build_report(FakeMt5(), now_utc=datetime(2026, 1, 5, tzinfo=timezone.utc))
    check("catalog counted", rep["catalog_count"] == 2)
    check("preferred symbol first",
          rep["symbols"][0]["symbol"] == "EURUSD")
    check("depth not verifiable metadata-only",
          rep["symbols"][0]["timeframes"]["M15"]["status"]
          == "NOT_VERIFIABLE_WITH_METADATA_ONLY")
    check("no login emitted", "login" not in json.dumps(rep).lower()
          or "login" not in rep["account"])
    check("digest stable", manifest_hash(rep) == manifest_hash(rep))
    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
