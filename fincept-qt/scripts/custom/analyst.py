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
from agent_engine import cross_examine, deterministic_red_team, synthesize, validate_report  # noqa: E402
from autopsy import autopsy  # noqa: E402
from journal import JournalEntry, r_multiple, stats  # noqa: E402
from intel_hub import IntelHub  # noqa: E402
from knowledge_base import KnowledgeBase, default_path as knowledge_default_path  # noqa: E402
from market_context import build_market_context, resolve_category  # noqa: E402
from mt5_sync import pair_deals, to_journal  # noqa: E402
from mtf import analyze_mtf  # noqa: E402
from orchestrator import run_team  # noqa: E402
from overlay import build_overlay, provisional_overlay  # noqa: E402
from performance import performance  # noqa: E402
from replay import candle_from_dict, session_from_payload  # noqa: E402
from research_team import parse_agent_json, plan_research, team_config  # noqa: E402
from monitor_events import process_batch as process_monitor_events  # noqa: E402
from monitor_qualification import qualify as qualify_monitor  # noqa: E402
from research_workspace import ResearchWorkspace, default_path as workspace_default_path  # noqa: E402
from risk import RiskLimits, check_limits, size_position, validate_limits  # noqa: E402
from scanner import ScanFilters, scan  # noqa: E402
from validator import DISCLAIMER as SMC_DISCLAIMER  # noqa: E402
from store import JournalStore  # noqa: E402

COMMANDS = {
    "risk-size": "volume for a trade from equity, entry, stop (RiskLimits overrides optional)",
    "risk-check": "evaluate account state against the risk limits; ok/reason",
    "journal-stats": "win rate, total R, expectancy, per-setup / per-session averages",
    "r-multiple": "R multiple of one closed trade (entry, stop, exit, side)",
    "autopsy": "why a trade list loses: worst session, overfit suspicion, advice",
    "monte-carlo": "bootstrap the return distribution of a trade list",
    "walk-forward": "rolling folds over an equity curve",
    "orchestrate": "multi-agent committee over a context dict; can veto",
    "overlay": "chart-ready SMC primitives (structure, OB, FVG, liquidity, PD, displacement)",
    "mtf": "hierarchical multi-timeframe confluence at one UTC instant (H4/H1/M15/M5/M1)",
    "replay": "one replay snapshot at --cursor: visible candles, optional SMC, simulated trades",
    "performance": "expectancy, profit factor, drawdown, win rate and R-multiple by instrument/session/timeframe/setup",
    "journal-import": "persist journal entries (e.g. MT5 history) in the local SQLite journal",
    "journal-query": "read back the durable journal, filtered",
    "journal-performance": "performance of everything stored in the durable journal",
    "scan": "multi-market SMC scan over {symbol: {timeframe: candles}} with filters",
    "context": "normalized market context for agents (SMC/MTF/validator/zones/news/journal)",
    "research-plan": "prompts per research agent + team config, no model call",
    "research-validate": "validate one agent report against the context and run the deterministic Red Team",
    "research-evaluate": "context + raw agent answers -> validation, Red Team, DecisionReport (host contract)",
    "monitor-events": "normalize SMC/MTF payloads into deduplicated monitor events (one batch per cycle)",
    "monitor-qualify": "correlate persisted events into qualifications and decide research eligibility (no LLM)",
    "workspace": "research sessions: start, save, list, get, cancel, rerun",
    "kb-import": "persist journal entries in the FTS5 knowledge base",
    "kb-query": "ranked full-text search over the knowledge base",
    "intel": "collect global intelligence (GDELT/BRVM/FRED/WorldBank/ECB/IMF/RSS) with cache and provenance",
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
    validate_limits(limits)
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
    limits = _limits(args)
    validate_limits(limits)
    return check_limits(state, limits, new_risk=args.new_risk)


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


def cmd_overlay(args) -> dict:
    rows = _read_payload(args.candles)
    if not isinstance(rows, list):
        raise ValueError("--candles must be a JSON array")
    candles = [candle_from_dict(r) for r in rows]
    analysis = _read_payload(args.analysis) if args.analysis else None
    layers = [x.strip() for x in args.layers.split(",") if x.strip()] if args.layers else None
    result = build_overlay(candles, analysis, layers)
    if args.forming:
        forming = candle_from_dict(_read_payload(args.forming))
        result["provisional"] = provisional_overlay(candles, forming)
    return result


def cmd_mtf(args) -> dict:
    payload = _read_payload(args.data)
    if not isinstance(payload, dict):
        raise ValueError("--data must be {timeframe: [candles]}")
    candles_by_tf = {
        tf: [candle_from_dict(r) for r in rows]
        for tf, rows in payload.items()
    }
    spec = _read_payload(args.spec) if args.spec else None
    return analyze_mtf(candles_by_tf, as_of=args.as_of, category=args.category, spec=spec)


def cmd_replay(args) -> dict:
    payload = _read_payload(args.payload) if args.payload else {}
    if args.candles:
        payload["candles"] = _read_payload(args.candles)
    if args.cursor is not None:
        payload["cursor"] = args.cursor
    if args.actions:
        payload["actions"] = _read_payload(args.actions)
    if args.balance is not None:
        payload["balance"] = args.balance
    if args.risk_pct is not None:
        payload["risk_pct"] = args.risk_pct
    if args.speed is not None:
        payload["speed"] = args.speed
    session = session_from_payload(payload)
    if args.playing:
        session.play()
    if args.open:
        if args.stop is None:
            raise ValueError("--open requires --stop")
        session.open_trade(args.open, stop=args.stop, entry=args.entry, target=args.target)
    if args.close is not None:
        session.close_trade(args.close, reason="cli")
    return session.snapshot(with_analysis=args.analyze)


def cmd_performance(args) -> dict:
    rows = _read_payload(args.trades)
    if not isinstance(rows, list):
        raise ValueError("--trades must be a JSON array")
    return performance(rows, start_equity=args.start_equity, risk_pct=args.risk_pct)


def cmd_journal_import(args) -> dict:
    rows = _read_payload(args.trades)
    if not isinstance(rows, list):
        raise ValueError("--trades must be a JSON array")
    with JournalStore(args.db) as store:
        imported = store.import_entries(rows, source=args.source)
        return {"imported": imported, "db": str(store.path), "count": store.count()}


def cmd_journal_query(args) -> dict:
    with JournalStore(args.db) as store:
        rows = store.query(symbol=args.symbol, session=args.session, setup=args.setup,
                           timeframe=args.timeframe, limit=args.limit)
        return {"count": len(rows), "db": str(store.path), "entries": rows}


def cmd_journal_performance(args) -> dict:
    with JournalStore(args.db) as store:
        result = store.performance(start_equity=args.start_equity, risk_pct=args.risk_pct)
        result["db"] = str(store.path)
        result["stored"] = store.count()
        return result


def cmd_scan(args) -> dict:
    payload = _read_payload(args.data)
    if not isinstance(payload, dict):
        raise ValueError("--data must be {symbol: {timeframe: [candles]}}")
    data = {
        symbol: {
            tf: [candle_from_dict(r) for r in rows]
            for tf, rows in (frames or {}).items()
        }
        for symbol, frames in payload.items()
    }
    filters = ScanFilters.from_dict(_read_payload(args.filters) if args.filters else None)
    return scan(data, filters)


def cmd_context(args) -> dict:
    return _context_from_args(args)


def _context_from_args(args) -> dict:
    if getattr(args, "context", None):
        return _read_payload(args.context)
    if not args.data:
        raise ValueError("--data or --context is required")
    payload = _read_payload(args.data)
    if not isinstance(payload, dict):
        raise ValueError("--data must be {timeframe: [candles]}")
    candles_by_tf = {tf: [candle_from_dict(r) for r in rows] for tf, rows in payload.items()}
    spec = _read_payload(args.spec) if args.spec else None
    journal_entries = _read_payload(args.journal) if args.journal else None
    news = _read_payload(args.news) if args.news else None
    macro = _read_payload(args.macro) if args.macro else None
    context = build_market_context(
        args.instrument, candles_by_tf, category=args.category, as_of=args.as_of,
        spec=spec, journal_entries=journal_entries, news_items=news, macro_items=macro,
        start_equity=args.start_equity, risk_pct=args.risk_pct)
    info = context.get("instrument", {})
    if info.get("category_mismatch"):
        # An explicit incoherent choice is refused, not silently used.
        raise ValueError(
            f"category mismatch: {info.get('symbol')} looks like "
            f"{info.get('inferred_category')}, not {info.get('requested_category')}")
    return context


def cmd_research_plan(args) -> dict:
    context = _context_from_args(args)
    agents = [a.strip() for a in args.agents.split(",") if a.strip()] if args.agents else None
    if getattr(args, "agent", None):
        agents = [args.agent]
    prior = _read_payload(args.prior) if getattr(args, "prior", None) else None
    if prior is not None and not isinstance(prior, dict):
        raise ValueError("--prior must be {agent: report or response}")
    plan = plan_research(context, agents=agents, max_chars=args.max_chars, prior=prior)
    plan["team_config"] = team_config()
    return plan


def cmd_research_validate(args) -> dict:
    context = _context_from_args(args)
    payload = _read_payload(args.report)
    validation = validate_report(payload, args.agent, context)
    reports = {args.agent: {"payload": payload, "validation": validation}}
    red_team = deterministic_red_team(context, reports)
    return {"validation": validation, "red_team": red_team,
            "disclaimer": SMC_DISCLAIMER,
            "decision": synthesize(context, reports, red_team)}


def cmd_research_evaluate(args) -> dict:
    """Host-facing: context + raw agent answers -> validation, Red Team, decision.

    Accepted per-agent shapes (backward compatible):
      * "raw text"                  - legacy host answer
      * {"response": text, ...meta} - AiResearchScreen envelope (provider,
                                      model, timestamps, retry_count)
      * {"payload": {...}}          - already parsed report
      * {"error": "..."}            - host LLM call failure for this agent
      * {...report...}              - bare payload object
    """
    context = _read_payload(args.context)
    raw = _read_payload(args.reports)
    if not isinstance(raw, dict):
        raise ValueError("--reports must be {agent: raw answer or payload}")
    _META_KEYS = ("provider", "model", "started_at", "completed_at", "retry_count",
                  "attempts", "requested_max_output_tokens", "prompt_tokens",
                  "completion_tokens", "reasoning_tokens", "visible_output_tokens",
                  "total_tokens", "finish_reason", "request_id", "response_empty",
                  "repair", "skipped", "reason", "prior_agents_received", "prior_reports_count",
                  "prior_parseable_agents", "prior_unusable_agents", "replanning_status")
    reports = {}
    for agent, value in raw.items():
        execution: dict = {}
        response_text = ""
        if isinstance(value, str):
            payload, error = parse_agent_json(value)
            response_text = value
        elif isinstance(value, dict) and "response" in value:
            response_text = str(value.get("response") or "")
            execution = {k: value[k] for k in _META_KEYS if value.get(k) not in (None, "")}
            if isinstance(value.get("attempts"), int):
                execution["attempts"] = value["attempts"]
            execution["response_chars"] = len(response_text)
            llm_error = str(value.get("error") or "")
            if llm_error and not response_text:
                execution.update({"status": "llm_error", "error": llm_error})
                reports[agent] = {"payload": None,
                                  "validation": {"ok": False, "errors": [llm_error]},
                                  "execution": execution, "error": llm_error}
                continue
            payload, error = parse_agent_json(response_text)
        elif isinstance(value, dict) and "payload" in value:
            payload, error = value.get("payload"), None
        elif isinstance(value, dict) and set(value.keys()) == {"error"}:
            llm_error = str(value.get("error") or "llm call failed")
            reports[agent] = {"payload": None,
                              "validation": {"ok": False, "errors": [llm_error]},
                              "execution": {"status": "llm_error", "error": llm_error,
                                            "response_chars": 0},
                              "error": llm_error}
            continue
        else:
            payload, error = value, None
        if not isinstance(payload, dict):
            entry = {"payload": None,
                     "validation": {"ok": False, "errors": [error or "no JSON payload"]}}
            if response_text:
                entry["raw_excerpt"] = response_text[:2000]
        else:
            entry = {"payload": payload, "validation": validate_report(payload, agent, context)}
        if execution:
            entry["execution"] = execution
        reports[agent] = entry
    red_team = deterministic_red_team(context, reports)
    cross = cross_examine(context, reports)
    findings = red_team + cross["findings"]
    decision = synthesize(context, reports, findings)
    return {"decision": decision, "disclaimer": SMC_DISCLAIMER,
            "red_team": findings,
            "cross_examination": cross,
            "agent_trace": decision["agent_trace"],
            "reports": {agent: _report_diagnostic(entry) for agent, entry in reports.items()}}


def cmd_monitor_events(args) -> dict:
    """Batch of watched instruments -> normalized, deduplicated SMC events."""
    return process_monitor_events(_read_payload(args.data))


def cmd_monitor_qualify(args) -> dict:
    """Persisted events -> correlated qualifications (no LLM, no dispatch)."""
    payload = _read_payload(args.data)
    if not isinstance(payload, dict):
        raise ValueError("--data must be {instruments: [...], policy: {...}}")
    return qualify_monitor(payload.get("instruments") or [],
                          policy=payload.get("policy"), now=payload.get("now"))


def _report_diagnostic(entry: dict) -> dict:
    """Validation result + why it failed, with a bounded raw excerpt.

    `ok`/`errors` stay at the top level so existing consumers keep working.
    """
    validation = dict(entry.get("validation") or {})
    execution = entry.get("execution") or {}
    if execution.get("status"):
        status = execution["status"]
    elif entry.get("error"):
        status = "llm_error"
    elif not isinstance(entry.get("payload"), dict):
        status = "parse_error"
    elif validation.get("ok") is False:
        status = "validation_failed"
    else:
        status = "success"
    diagnostic = {"status": status, **validation}
    if entry.get("error"):
        diagnostic["error"] = str(entry["error"])[:500]
    if entry.get("raw_excerpt"):
        diagnostic["raw_excerpt"] = str(entry["raw_excerpt"])[:1000]
    if execution:
        diagnostic["execution"] = execution
    return diagnostic


def _session_payload(session):
    """CLI view of a session row.

    Rows carry the nullable DB `error` column (null after start, "" after a
    save); emitting it made JSON consumers that key on the presence of
    "error" (the AI Research screen) treat a successful start/save/get as a
    Python failure. A null/empty error is dropped; a real error string is
    kept.
    """
    if session is None:
        return None
    return {k: v for k, v in session.items()
            if not (k == "error" and (v is None or v == ""))}


def cmd_workspace(args) -> dict:
    with ResearchWorkspace(args.db or workspace_default_path()) as ws:
        if args.action == "start":
            timeframes = [t.strip() for t in (args.timeframes or "").split(",") if t.strip()]
            # "auto" is resolved here: the stored session keeps a real category.
            category = resolve_category(args.instrument, args.category)["category"]
            return _session_payload(ws.start(args.instrument, category, timeframes,
                                            args.as_of or "", args.context_hash or ""))
        if args.action == "save":
            result = _read_payload(args.result) if args.result else None
            saved = _session_payload(ws.save(args.session, result=result,
                                             status=args.status or "completed"))
            return saved or {"error": "session not found"}
        if args.action == "list":
            sessions = [_session_payload(s) for s in ws.list(limit=args.limit, status=args.status)]
            return {"sessions": sessions, "db": ws.path}
        if args.action == "get":
            return _session_payload(ws.get(args.session)) or {"error": "session not found"}
        if args.action == "cancel":
            return _session_payload(ws.cancel(args.session)) or {"error": "session not found"}
        if args.action == "rerun":
            return _session_payload(ws.rerun(args.session)) or {"error": "session not found"}
    raise ValueError(f"unknown workspace action {args.action}")


def cmd_kb_import(args) -> dict:
    rows = _read_payload(args.trades)
    if not isinstance(rows, list):
        raise ValueError("--trades must be a JSON array")
    with KnowledgeBase(args.db or knowledge_default_path()) as kb:
        imported = kb.import_journal(rows)
        return {"imported": imported, "db": kb.path, "stats": kb.stats()}


def cmd_kb_query(args) -> dict:
    with KnowledgeBase(args.db or knowledge_default_path()) as kb:
        results = kb.query(args.text, top=args.limit, kind=args.kind)
        return {"count": len(results), "results": results, "db": kb.path, "stats": kb.stats()}


def cmd_intel(args) -> dict:
    requests = _read_payload(args.requests) if args.requests else []
    if not isinstance(requests, list):
        raise ValueError("--requests must be a JSON array of {source, params}")
    hub = IntelHub(cache_path=args.cache)
    collection = hub.collect(requests)
    resolved = resolve_category(args.instrument, args.category)
    return {"collection": collection, "category": resolved,
            "context": hub.market_context(collection, args.instrument, resolved["category"])}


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

    p = sub.add_parser("overlay", help=COMMANDS["overlay"])
    p.add_argument("--candles", required=True, help="JSON array of candles (- for stdin)")
    p.add_argument("--analysis", default=None, help="JSON SMC snapshot (computed when omitted)")
    p.add_argument("--layers", default=None, help="comma-separated layer ids")
    p.add_argument("--forming", default=None, help="JSON of the forming candle to label provisional detections")
    p.set_defaults(func=cmd_overlay)

    p = sub.add_parser("mtf", help=COMMANDS["mtf"])
    p.add_argument("--data", required=True, help="{timeframe: [candles]} (- for stdin)")
    p.add_argument("--as-of", default=None, help="UTC decision instant (ISO-8601)")
    p.add_argument("--category", default="fx", choices=("fx", "index", "commodity", "synthetic", "crypto"))
    p.add_argument("--spec", default=None, help="JSON strategy spec for the validator")
    p.set_defaults(func=cmd_mtf)

    p = sub.add_parser("replay", help=COMMANDS["replay"])
    p.add_argument("--payload", default=None, help="full session JSON (candles/cursor/actions/...)")
    p.add_argument("--candles", default=None, help="JSON array of candles")
    p.add_argument("--cursor", type=int, default=None)
    p.add_argument("--actions", default=None, help="JSON array of recorded actions")
    p.add_argument("--balance", type=float, default=None)
    p.add_argument("--risk-pct", type=float, default=None)
    p.add_argument("--speed", type=float, default=None)
    p.add_argument("--playing", action="store_true")
    p.add_argument("--open", choices=("buy", "sell"), default=None)
    p.add_argument("--entry", type=float, default=None)
    p.add_argument("--stop", type=float, default=None)
    p.add_argument("--target", type=float, default=None)
    p.add_argument("--close", type=float, default=None, help="exit price of the open position")
    p.add_argument("--analyze", action="store_true", help="include SMC on the visible candles only")
    p.set_defaults(func=cmd_replay)

    p = sub.add_parser("performance", help=COMMANDS["performance"])
    p.add_argument("--trades", required=True, help="JSON array of journal entries (- for stdin)")
    p.add_argument("--start-equity", type=float, default=None)
    p.add_argument("--risk-pct", type=float, default=1.0)
    p.set_defaults(func=cmd_performance)

    p = sub.add_parser("journal-import", help=COMMANDS["journal-import"])
    p.add_argument("--trades", required=True, help="JSON array of journal entries (- for stdin)")
    p.add_argument("--db", default=None)
    p.add_argument("--source", default="manual")
    p.set_defaults(func=cmd_journal_import)

    p = sub.add_parser("journal-query", help=COMMANDS["journal-query"])
    p.add_argument("--db", default=None)
    p.add_argument("--symbol", default=None)
    p.add_argument("--session", default=None)
    p.add_argument("--setup", default=None)
    p.add_argument("--timeframe", default=None)
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(func=cmd_journal_query)

    p = sub.add_parser("journal-performance", help=COMMANDS["journal-performance"])
    p.add_argument("--db", default=None)
    p.add_argument("--start-equity", type=float, default=None)
    p.add_argument("--risk-pct", type=float, default=1.0)
    p.set_defaults(func=cmd_journal_performance)

    p = sub.add_parser("scan", help=COMMANDS["scan"])
    p.add_argument("--data", required=True, help="{symbol: {timeframe: [candles]}} (- for stdin)")
    p.add_argument("--filters", default=None, help="JSON ScanFilters object")
    p.set_defaults(func=cmd_scan)

    def add_context_args(sp):
        sp.add_argument("--instrument", default="Volatility 75 Index")
        sp.add_argument("--data", default=None, help="{timeframe: [candles]} (- for stdin)")
        sp.add_argument("--context", default=None,
                        help="existing MarketContext JSON (@file); skips --data")
        sp.add_argument("--category", default="auto",
                        choices=("auto", "fx", "index", "commodity", "synthetic", "crypto"))
        sp.add_argument("--as-of", default=None, help="UTC decision instant (ISO-8601)")
        sp.add_argument("--spec", default=None, help="JSON strategy spec for the validator")
        sp.add_argument("--journal", default=None, help="JSON array of journal entries")
        sp.add_argument("--news", default=None, help="JSON array of news items")
        sp.add_argument("--macro", default=None, help="JSON array of macro items")
        sp.add_argument("--start-equity", type=float, default=None)
        sp.add_argument("--risk-pct", type=float, default=1.0)

    p = sub.add_parser("context", help=COMMANDS["context"])
    add_context_args(p)
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("research-plan", help=COMMANDS["research-plan"])
    add_context_args(p)
    p.add_argument("--agents", default=None, help="comma-separated agent ids")
    p.add_argument("--agent", default=None, help="plan this agent only")
    p.add_argument("--prior", default=None,
                   help="JSON reports already produced ({agent: report}, - or @file)")
    p.add_argument("--max-chars", type=int, default=6000)
    p.set_defaults(func=cmd_research_plan)

    p = sub.add_parser("research-validate", help=COMMANDS["research-validate"])
    add_context_args(p)
    p.add_argument("--agent", required=True)
    p.add_argument("--report", required=True, help="JSON agent report (- for stdin)")
    p.set_defaults(func=cmd_research_validate)

    p = sub.add_parser("research-evaluate", help=COMMANDS["research-evaluate"])
    p.add_argument("--context", required=True, help="MarketContext JSON (@file)")
    p.add_argument("--reports", required=True, help="{agent: raw answer} JSON (@file)")
    p.set_defaults(func=cmd_research_evaluate)

    p = sub.add_parser("monitor-events", help=COMMANDS["monitor-events"])
    p.add_argument("--data", required=True,
                   help="{instruments: [{symbol, category, mtf, provisional}]} JSON (- stdin, @file)")
    p.set_defaults(func=cmd_monitor_events)

    p = sub.add_parser("monitor-qualify", help=COMMANDS["monitor-qualify"])
    p.add_argument("--data", required=True,
                   help="{instruments: [{symbol, events, context}], policy} JSON (- stdin, @file)")
    p.set_defaults(func=cmd_monitor_qualify)

    p = sub.add_parser("workspace", help=COMMANDS["workspace"])
    p.add_argument("--action", required=True,
                   choices=("start", "save", "list", "get", "cancel", "rerun"))
    p.add_argument("--db", default=None)
    p.add_argument("--session", default=None)
    p.add_argument("--result", default=None, help="JSON result for the save action")
    p.add_argument("--status", default=None,
                   choices=("pending", "running", "completed", "cancelled", "failed"),
                   help="save status (default completed) or list filter")
    p.add_argument("--context-hash", default=None)
    p.add_argument("--instrument", default="Volatility 75 Index")
    p.add_argument("--category", default="auto",
                   choices=("auto", "fx", "index", "commodity", "synthetic", "crypto"))
    p.add_argument("--timeframes", default="H4,H1,M15,M5,M1")
    p.add_argument("--as-of", default=None)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_workspace)

    p = sub.add_parser("kb-import", help=COMMANDS["kb-import"])
    p.add_argument("--trades", required=True, help="JSON array of journal entries (- for stdin)")
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_kb_import)

    p = sub.add_parser("kb-query", help=COMMANDS["kb-query"])
    p.add_argument("--text", required=True)
    p.add_argument("--db", default=None)
    p.add_argument("--kind", default=None)
    p.add_argument("--limit", type=int, default=5)
    p.set_defaults(func=cmd_kb_query)

    p = sub.add_parser("intel", help=COMMANDS["intel"])
    p.add_argument("--requests", required=True,
                   help="JSON array of {source, params} (- for stdin)")
    p.add_argument("--cache", default=None)
    p.add_argument("--instrument", default="Volatility 75 Index")
    p.add_argument("--category", default="auto",
                   choices=("auto", "fx", "index", "commodity", "synthetic", "crypto"))
    p.set_defaults(func=cmd_intel)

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
