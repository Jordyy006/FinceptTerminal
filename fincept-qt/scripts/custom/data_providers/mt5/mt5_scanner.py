"""Multi-symbol SMC scanner over MetaTrader 5 (read-only).

Fetches each symbol's timeframes from MT5, runs the deterministic SMC scanner
and optionally pushes the matches to an ntfy topic.

    python mt5_scanner.py --symbols EURUSD,GBPUSD,USDJPY --timeframes M15,H1
    python mt5_scanner.py --symbols EURUSD --filters '{"require_sweep": true}'
    python mt5_scanner.py --symbols EURUSD --notify-topic smc-alerts

Output is one JSON object on stdout. Nothing is ever sent to the broker.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_CUSTOM_ROOT = Path(__file__).resolve().parents[2]
_SMC_DIR = _CUSTOM_ROOT / "trading_engines" / "smc"
_NTFY_DIR = _CUSTOM_ROOT / "integrations" / "ntfy"
_HERE = Path(__file__).resolve().parent
for _p in (_SMC_DIR, _NTFY_DIR, _HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mt5_provider import _fetch  # noqa: E402  (same package, reuses one MT5 session per symbol)
from scanner import ScanFilters, notification_text, scan  # noqa: E402


def _read_payload(raw: str | None) -> dict:
    if not raw:
        return {}
    if raw == "-":
        text = sys.stdin.read()
    elif raw.startswith("@"):
        text = Path(raw[1:]).read_text(encoding="utf-8")
    else:
        text = raw
    return json.loads(text)


def collect(symbols: list[str], timeframes: list[str], count: int) -> tuple[dict, dict]:
    """{symbol: {tf: [Candle]}} plus per-symbol errors."""
    data: dict = {}
    errors: dict = {}
    for symbol in symbols:
        try:
            first, by_tf = _fetch(symbol, timeframes, count)
            # The forming bar must never reach the SMC scanner.
            data[symbol] = {tf: [c for c in rows if c.is_closed] for tf, rows in by_tf.items()}
        except Exception as exc:  # MT5 missing, symbol unknown, no history...
            errors[symbol] = str(exc)
    return data, errors


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Read-only multi-symbol SMC scanner over MT5.")
    p.add_argument("--symbols", default="EURUSD,GBPUSD,USDJPY")
    p.add_argument("--timeframes", default="M15,H1")
    p.add_argument("--count", type=int, default=300)
    p.add_argument("--filters", default=None, help="JSON, @file or - for stdin")
    p.add_argument("--notify-topic", default=None)
    p.add_argument("--notify-server", default="https://ntfy.sh")
    a = p.parse_args(argv)

    symbols = [s.strip() for s in a.symbols.split(",") if s.strip()]
    timeframes = [t.strip().upper() for t in a.timeframes.split(",") if t.strip()]

    try:
        filters = ScanFilters.from_dict(_read_payload(a.filters))
        data, errors = collect(symbols, timeframes, a.count)
        result = scan(data, filters)
        result["errors"].update(errors)
        result["symbols_requested"] = symbols
        result["timeframes"] = timeframes

        if a.notify_topic and result["matches"]:
            from notify import send
            text = notification_text(result["matches"])
            result["notification"] = send(a.notify_topic, text["message"],
                                          title=text["title"], server=a.notify_server)
    except Exception as exc:
        result = {"error": str(exc)}

    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
