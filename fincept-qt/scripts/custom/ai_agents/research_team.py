"""AI research team orchestration (P3.3).

Runs the ten agents in explicit rounds on ONE shared MarketContext:

    analysis   market_context, smc, quant, macro, news   (independent)
    debate     bull, bear                                 (see the analysis)
    closing    risk, red_team                             (see everything)
    synthesis  synthesizer report + deterministic DecisionReport

The LLM call is injected (`llm_fn(agent_id, messages) -> str`). No provider,
API key or HTTP client lives here: the host route (AgentService/LlmService in
the terminal) owns that, and tests inject a scripted function.

    result = run_research(context, llm_fn)
    plan = plan_research(context)   # prompts only, no model call
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from agent_engine import (AGENT_SPECS, ENGINE_VERSION, ROLES, agent_prompt, cross_examine,
                          deterministic_red_team, synthesize, validate_report)

ANALYSIS_AGENTS = ("market_context", "smc_analyst", "quant_analyst", "macro_analyst", "news_analyst")
DEBATE_AGENTS = ("bull_researcher", "bear_researcher")
CLOSING_AGENTS = ("risk_analyst", "red_team")
SYNTHESIS_AGENTS = ("synthesizer",)


@dataclass
class ResearchConfig:
    max_chars_per_agent: int = 6000
    max_llm_calls: int = 12
    max_total_chars: int = 200000
    max_retries: int = 1


def team_config(models: dict | None = None) -> dict:
    """Team definition for the existing AgentService team runner."""
    models = models or {}
    return {
        "team": "fincept_ai_research_center",
        "members": [
            {"id": agent, "role": AGENT_SPECS[agent]["role"], "model": models.get(agent, "")}
            for agent in ROLES
        ],
        "rounds": {"analysis": list(ANALYSIS_AGENTS), "debate": list(DEBATE_AGENTS),
                   "closing": list(CLOSING_AGENTS), "synthesis": list(SYNTHESIS_AGENTS)},
        "rule": "The SMC engine verdict is immutable input. The report may conclude "
                "that there is not enough evidence.",
    }


def plan_research(context: dict, agents=None, max_chars: int = 6000,
                  prior: dict | None = None) -> dict:
    """Prompt plan without any model call (useful for the host and the CLI).

    `prior` carries the reports already produced in this run. The host
    re-plans a later-round agent (debate, closing, synthesis) with it so the
    Red Team really sees the other agents' answers instead of a static plan
    built before any of them existed.
    """
    agents = agents or ROLES
    return {
        "engine_version": ENGINE_VERSION,
        "context_hash": context.get("context_hash"),
        "as_of": context.get("as_of"),
        "agents": [{"agent": agent, "messages": agent_prompt(agent, context, prior, max_chars)}
                   for agent in agents],
    }


def _json_error(exc: json.JSONDecodeError) -> str:
    return f"{exc.msg} at line {exc.lineno} column {exc.colno} (char {exc.pos})"


def parse_agent_json(text: str) -> tuple[dict | None, str | None]:
    text = text or ""
    if not text.strip():
        return None, "empty answer"
    try:
        value = json.loads(text)
        return (value, None) if isinstance(value, dict) else (None, "answer is not a JSON object")
    except json.JSONDecodeError as exc:
        first_error = _json_error(exc)
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            value = json.loads(text[start:end + 1])
            return (value, None) if isinstance(value, dict) else (None, "answer is not a JSON object")
        except json.JSONDecodeError as exc:
            return None, f"invalid JSON answer: {_json_error(exc)}"
    return None, f"invalid JSON answer: {first_error} (no JSON object found)"


def run_research(context: dict, llm_fn, config: ResearchConfig | None = None,
                 cancel=None) -> dict:
    """Run the team. `cancel()` truthy stops before the next call."""
    config = config or ResearchConfig()
    reports: dict[str, dict] = {}
    transcript: list[dict] = []
    budget = {"calls": 0, "chars_in": 0, "chars_out": 0}

    def cancelled() -> bool:
        return bool(cancel and cancel())

    def call(agent: str, prior: dict | None = None) -> dict:
        if budget["calls"] >= config.max_llm_calls:
            entry = {"payload": None, "validation": {"ok": False, "errors": ["llm call budget exhausted"]}}
            reports[agent] = entry
            transcript.append({"agent": agent, "skipped": "call_budget"})
            return entry
        if cancelled():
            entry = {"payload": None, "validation": {"ok": False, "errors": ["cancelled"]}}
            reports[agent] = entry
            transcript.append({"agent": agent, "skipped": "cancelled"})
            return entry

        messages = agent_prompt(agent, context, prior, config.max_chars_per_agent)
        chars_in = sum(len(m["content"]) for m in messages)
        if budget["chars_in"] + chars_in > config.max_total_chars:
            entry = {"payload": None, "validation": {"ok": False, "errors": ["char budget exhausted"]}}
            reports[agent] = entry
            transcript.append({"agent": agent, "skipped": "char_budget"})
            return entry

        raw, error, attempts = "", None, 0
        while attempts <= config.max_retries:
            if budget["calls"] >= config.max_llm_calls:
                error = "llm call budget exhausted during retry"
                break
            budget["calls"] += 1
            budget["chars_in"] += chars_in
            attempts += 1
            try:
                raw = llm_fn(agent, messages) or ""
                error = None
                break
            except Exception as exc:  # retry, then isolate the failure
                raw = ""
                error = f"{type(exc).__name__}: {exc}"
        budget["chars_out"] += len(raw)

        if error:
            entry = {"payload": None, "validation": {"ok": False, "errors": [error]},
                     "error": error, "attempts": attempts}
        else:
            payload, parse_error = parse_agent_json(raw)
            if parse_error:
                entry = {"payload": None, "validation": {"ok": False, "errors": [parse_error]},
                         "raw_excerpt": raw[:2000], "attempts": attempts}
            else:
                entry = {"payload": payload,
                         "validation": validate_report(payload, agent, context),
                         "attempts": attempts}
        reports[agent] = entry
        transcript.append({"agent": agent, "chars_in": chars_in, "chars_out": len(raw),
                           "attempts": attempts, "error": entry.get("error", "")})
        return entry

    for agent in ANALYSIS_AGENTS:
        call(agent)
    for agent in DEBATE_AGENTS:
        call(agent, reports)
    for agent in CLOSING_AGENTS:
        call(agent, reports)
    for agent in SYNTHESIS_AGENTS:
        call(agent, reports)

    cross = cross_examine(context, reports)
    red_team_findings = deterministic_red_team(context, reports) + cross["findings"]
    decision = synthesize(context, reports, red_team_findings)
    return {
        "context_hash": context.get("context_hash"),
        "as_of": context.get("as_of"),
        "agent_order": list(ROLES),
        "reports": reports,
        "red_team": red_team_findings,
        "cross_examination": cross,
        "decision": decision,
        "transcript": transcript,
        "budget": budget,
        "budget_limits": {"max_llm_calls": config.max_llm_calls,
                          "max_total_chars": config.max_total_chars},
    }
