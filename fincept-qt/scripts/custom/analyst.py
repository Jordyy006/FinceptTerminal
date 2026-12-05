"""Single entry point for the custom analytics engines.

The other modules under `scripts/custom/` are libraries. The terminal's
`python` MCP tool only runs scripts that expose an `if __name__ ==
"__main__"` block, so this file is the bridge the built-in chat/agent uses to
reach risk sizing, journal statistics, strategy autopsy, Monte Carlo / walk
forward and the multi-agent committee.

Every subcommand prints one JSON object on stdout. Payloads accept `-`
(stdin), `@path` (file) or inline JSON.

    python analyst.py list
    python analyst.py risk-size --equity 10000 --entry 1.1000 --stop 1.0950
    python analyst.py risk-check --state - --new-risk 50
    python analyst.py journal-stats --trades -
    python analyst.py r-multiple --entry 1.10 --stop 1.09 --exit 1.13 --side buy
    python analyst.py autopsy --trades -
    python analyst.py monte-carlo --returns - --sims 2000
    python analyst.py walk-forward --equity - --window 50
    python analyst.py orchestrate --context -

Read-only by design: no module here sends an order or touches an account.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_CUSTOM_ROOT = Path(__file__).resolve().parent
for _sub in (
    "trading_engines/smc",
    "trading_engines/backtesting",
    "trading_engines/risk",
    "trading_engines/journal",
    "trading_engines/strategies",
    "ai_agents",
):
    _p = str(_CUSTOM_ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from advanced import monte_carlo, walk_forward  # noqa: E402
from autopsy import autopsy  # noqa: E402
from journal import JournalEntry, r_multiple, stats  # noqa: E402
from orchestrator import run_team  # noqa: E402
from risk import RiskLimits, check_limits, size_position  # noqa: E402

COMMANDS = {
    "risk-size": "volume for a trade from equity, entry, stop (RiskLimits overrides optional)",
    "risk-check": "evaluate account state against the risk limits; ok/reason",
    "journal-stats": "win rate, total R, expectancy, per-setup / per-session averages",
    "r-multiple": "R multiple of one closed trade (entry, stop, exit, side)",
    "autopsy": "why a trade list loses: worst session, overfit suspicion, advice",
    "monte-carlo": "bootstrap the return distribution of a trade list",
    "walk-forward": "rolling folds over an equity curve",
    "orchestrate": "multi-agent committee over a context dict; can veto",
}


def _read_payload(raw: str):
    """`-` = stdin, `@path` = file, anything else = inline JSON."""
    if raw == "-":
        text = sys.stdin.read()
    elif raw.startswith("@"):
        text = Path(raw[1:]).read_text(encoding="utf-8")
    else:
        text = raw
    return json.loads(text)


def _limits(args) -> RiskLimits:
    limits = RiskLimits()
    if args.limits is not None:
        for key, value in _read_payload(args.limits).items():
            if hasattr(limits, key):
                setattr(limits, key, value)
    if args.risk_pct is not None:
        limits.max_risk_pct = args.risk_pct
    return limits


def _journal_entry(row: dict) -> JournalEntry:
    allowed = set(JournalEntry.__dataclass_fields__)
    return JournalEntry(**{k: v for k, v in row.items() if k in allowed})


def cmd_list(_args) -> dict:
    return {"commands": COMMANDS}


def cmd_risk_size(args) -> dict:
    limits = _limits(args)
    return size_position(
        equity=args.equity,
        entry=args.entry,
        stop=args.stop,
        limits=limits,
        tick_size=args.tick_size,
        tick_value=args.tick_value,
    )


def cmd_risk_check(args) -> dict:
    state = _read_payload(args.state)
    if not isinstance(state, dict):
        raise ValueError("--state must be a JSON object")
    return check_limits(state, _limits(args), new_risk=args.new_risk)


def cmd_journal_stats(args) -> dict:
    rows = _read_payload(args.trades)
    if not isinstance(rows, list):
        raise ValueError("--trades must be a JSON array of journal entries")
    return stats(_journal_entry(r) for r in rows)


def cmd_r_multiple(args) -> dict:
    value = r_multiple(args.entry, args.stop, args.exit, args.side)
    return {"r_multiple": value}


def cmd_autopsy(args) -> dict:
    rows = _read_payload(args.trades)
    if not isinstance(rows, list):
        raise ValueError("--trades must be a JSON array")
    # Journal entries carry `r_multiple`, while autopsy() reads `r`. Accept both
    # so the same journal-stats payload can be piped straight into autopsy.
    normalized = []
    for row in rows:
        if isinstance(row, dict) and "r" not in row and "r_multiple" in row:
            row = {**row, "r": row["r_multiple"]}
        normalized.append(row)
    return autopsy(normalized)


def cmd_monte_carlo(args) -> dict:
    returns = _read_payload(args.returns)
    if not isinstance(returns, list) or not returns:
        raise ValueError("--returns must be a non-empty JSON array of numbers")
    return monte_carlo(returns, n_sims=args.sims, seed=args.seed)


def cmd_walk_forward(args) -> dict:
    curve = _read_payload(args.equity)
    if not isinstance(curve, list) or not curve:
        raise ValueError("--equity must be a non-empty JSON array of numbers")
    folds = walk_forward(curve, window=args.window)
    return {"folds": folds, "count": len(folds)}


def cmd_orchestrate(args) -> dict:
    ctx = _read_payload(args.context)
    if not isinstance(ctx, dict):
        raise ValueError("--context must be a JSON object")
    return run_team(ctx)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="analyst",
        description="Risk, journal, autopsy, backtest diagnostics and the agent committee.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="list the available subcommands")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("risk-size", help=COMMANDS["risk-size"])
    p.add_argument("--equity", type=float, required=True)
    p.add_argument("--entry", type=float, required=True)
    p.add_argument("--stop", type=float, required=True)
    p.add_argument("--tick-size", type=float, default=0.0)
    p.add_argument("--tick-value", type=float, default=0.0)
    p.add_argument("--risk-pct", type=float, default=None)
    p.add_argument("--limits", default=None, help="JSON object of RiskLimits overrides")
    p.set_defaults(func=cmd_risk_size)

    p = sub.add_parser("risk-check", help=COMMANDS["risk-check"])
    p.add_argument("--state", required=True, help="JSON: {equity, peak_equity, daily_pnl, ...}")
    p.add_argument("--new-risk", type=float, default=0.0)
    p.add_argument("--risk-pct", type=float, default=None)
    p.add_argument("--limits", default=None, help="JSON object of RiskLimits overrides")
    p.set_defaults(func=cmd_risk_check)

    p = sub.add_parser("journal-stats", help=COMMANDS["journal-stats"])
    p.add_argument("--trades", required=True, help="JSON array of journal entries (- for stdin)")
    p.set_defaults(func=cmd_journal_stats)

    p = sub.add_parser("r-multiple", help=COMMANDS["r-multiple"])
    p.add_argument("--entry", type=float, required=True)
    p.add_argument("--stop", type=float, required=True)
    p.add_argument("--exit", type=float, required=True)
    p.add_argument("--side", choices=("buy", "sell"), default="buy")
    p.set_defaults(func=cmd_r_multiple)

    p = sub.add_parser("autopsy", help=COMMANDS["autopsy"])
    p.add_argument("--trades", required=True, help="JSON array of {session, r, params} (- for stdin)")
    p.set_defaults(func=cmd_autopsy)

    p = sub.add_parser("monte-carlo", help=COMMANDS["monte-carlo"])
    p.add_argument("--returns", required=True, help="JSON array of trade returns (- for stdin)")
    p.add_argument("--sims", type=int, default=1000)
    p.add_argument("--seed", type=int, default=42)
    p.set_defaults(func=cmd_monte_carlo)

    p = sub.add_parser("walk-forward", help=COMMANDS["walk-forward"])
    p.add_argument("--equity", required=True, help="JSON array of equity values (- for stdin)")
    p.add_argument("--window", type=int, default=50)
    p.set_defaults(func=cmd_walk_forward)

    p = sub.add_parser("orchestrate", help=COMMANDS["orchestrate"])
    p.add_argument("--context", required=True, help="JSON object with smc/stats/macro/risk (- for stdin)")
    p.set_defaults(func=cmd_orchestrate)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = args.func(args)
    except Exception as exc:  # surfaced to the agent as JSON, not a traceback
        json.dump({"error": f"{type(exc).__name__}: {exc}"}, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 1
    json.dump(result, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
