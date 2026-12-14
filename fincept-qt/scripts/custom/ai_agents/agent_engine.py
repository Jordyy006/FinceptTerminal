"""Agent definitions and contracts (P3.3).

This module turns the shared MarketContext into per-agent prompts with strict
data scopes, validates structured agent answers, runs deterministic Red Team
checks and assembles the final DecisionReport.

It owns NO LLM provider or API key. The host injects `llm_fn(agent_id,
messages) -> str`; in production that is the existing AgentService/LlmService
route (ModelRouter + ProviderCatalog), in tests a scripted function.

Hard rules
    * an agent only receives the context sections listed in its `allowed_data`;
    * every claim needs evidence with a source and a timestamp;
    * the SMC engine verdict is copied, never recomputed or overridden;
    * the Quant Analyst may not quote a statistic that is not in history_stats;
    * the Macro Analyst answers NOT_APPLICABLE for synthetic indices.
"""

from __future__ import annotations

import hashlib
import json
import re

# Bumped whenever the report contract changes: lets a run be matched to the
# code that produced it (a stale script in an install folder is otherwise
# indistinguishable from a fresh one).
ENGINE_VERSION = "fincept-agent-engine/3.13"

ROLES = ("market_context", "smc_analyst", "quant_analyst", "macro_analyst", "news_analyst",
         "bull_researcher", "bear_researcher", "risk_analyst", "red_team", "synthesizer")

OUTPUT_SCHEMA = {
    "agent": "<your exact agent id>",
    "role": "<your exact role name>",
    "findings": ["<short, evidence-backed statement>"],
    "evidence": [{"claim": "<what it supports>", "source": "<datahub:...|journal:...|mt5:...|gdelt:...|brvm:...>",
                  "timestamp": "<UTC ISO-8601>"}],
    "scenarios": {"bullish": ["..."], "bearish": ["..."]},
    "invalidations": [{"kind": "invalidation",
                       "scenario": "<the scenario this condition voids>",
                       "event": "<what happens>", "level": "<price or null>",
                       "timeframe": "<H4|H1|M15|M5|M1|shared>",
                       "logic": "all|any (optional)",
                       "sequence": "<optional order>"}],
    "execution_blockers": ["<condition that currently blocks execution>"],
    "activation_conditions": ["<condition that would enable the setup>"],
    "case_kind": "correction|reversal|continuation|unclassified",
    "confidence": "low|medium|high",
    "insufficient_evidence": False,
}

CASE_KINDS = ("correction", "reversal", "continuation", "unclassified")
CONDITION_KINDS = ("invalidation", "execution_blocker", "activation_condition",
                   "structural_guard", "research_requirement", "sizing_prerequisite",
                   "not_applicable")
PRIMARY_CONDITION_KINDS = ("invalidation", "execution_blocker", "activation_condition")

# An item that declares itself not applicable / informational only can never
# block execution or activate a setup.
_NOT_APPLICABLE_MARKERS = ("not_applicable", "not applicable", "informational only",
                           "non-contributory", "non contributory")

# Scenario taxonomy suggested to the agents for invalidation attribution.
SCENARIO_TAXONOMY = ("bearish_continuation", "bearish_invalidation", "bullish_reversal",
                     "bullish_correction", "execution_timing")

_SENTINELS = {"", "not_applicable", "not applicable", "n/a", "na", "none", "null", "-",
              "not relevant", "no invalidation"}


def is_sentinel(value) -> bool:
    """True for placeholder values that carry no invalidation content."""
    return str(value or "").strip().lower() in _SENTINELS

EVIDENCE_SOURCE_PREFIXES = ("datahub:", "smc:", "mtf:", "journal:", "mt5:", "gdelt:", "brvm:",
                            "macro:", "news:", "context:", "backtest:")

_NUMERIC_CLAIM = re.compile(r"(\d+(?:[.,]\d+)?\s*%|\bprobabilit|\bexpected\b|\bwin\s*rate\b|\bprofit\s*factor\b)", re.I)

AGENT_SPECS = {
    "market_context": {
        "role": "Market Context Analyst",
        "instructions": "Describe the regime from the shared snapshot: session, volatility, data quality, "
                        "alignment between timeframes. Never invent missing data.",
        "rules": "Only cite values present in the context. Say explicitly when a timeframe is missing or stale.",
        "allowed_data": ["instrument", "as_of", "smc.mtf", "data_quality", "volatility"],
    },
    "smc_analyst": {
        "role": "SMC Analyst",
        "instructions": "Read structure, order blocks, FVGs, liquidity and premium/discount per timeframe. "
                        "Distinguish a lower-timeframe correction from a structural contradiction.",
        "rules": "The engine verdict is immutable: explain it, never change it. Cite the timeframe of every event.",
        "allowed_data": ["instrument", "as_of", "smc.per_timeframe", "smc.mtf", "zones", "events"],
    },
    "quant_analyst": {
        "role": "Quant Analyst",
        "instructions": "Summarize only the statistics present in history_stats (journal or backtest results). "
                        "If history_stats is unavailable or empty: set insufficient_evidence=true, cite NO "
                        "statistic (no win rate, profit factor, probability or percentage), and report only "
                        "what is actually observable in the allowed data.",
        "rules": "Never invent a probability, win rate or profit factor. Never present an unvalidated "
                 "backtest as established performance. An unavailable history is a valid answer, not a gap "
                 "to fill.",
        "allowed_data": ["instrument", "as_of", "history_stats"],
    },
    "macro_analyst": {
        "role": "Macro Analyst",
        "instructions": "Link macro events to the instrument when the category is affected by them. "
                        "For synthetic indices answer NOT_APPLICABLE.",
        "rules": "A synthetic index is generated by its own mechanism: macro events are not explanatory "
                 "factors. Never force a causal link.",
        "allowed_data": ["instrument", "as_of", "macro_news"],
    },
    "news_analyst": {
        "role": "News Analyst",
        "instructions": "Identify catalysts and their provenance. Separate confirmed facts from headlines.",
        "rules": "Every item must keep its source and timestamp. For synthetic indices, news is informational only.",
        "allowed_data": ["instrument", "as_of", "macro_news"],
    },
    "bull_researcher": {
        "role": "Bull Researcher",
        "instructions": "Build the strongest honest bullish case, then say what would falsify it. "
                        "Declare case_kind explicitly: correction (counter-move inside a bearish structure), "
                        "reversal (confirmed structural turn), continuation or unclassified.",
        "rules": "Use only the available data. If the engine verdict is bearish, a counter-move is a "
                 "correction unless you can show confirmed structural evidence for a reversal. "
                 "case_kind is mandatory and must not be inferred from a single word.",
        "allowed_data": ["instrument", "as_of", "smc.mtf", "zones", "events", "history_stats"],
    },
    "bear_researcher": {
        "role": "Bear Researcher",
        "instructions": "Build the strongest honest bearish case AND attack the bull case: why could it fail? "
                        "Declare case_kind explicitly: continuation, reversal, correction or unclassified.",
        "rules": "Quote the evidence you attack. No invented numbers. case_kind is mandatory and describes "
                 "your own case, not the bull's.",
        "allowed_data": ["instrument", "as_of", "smc.mtf", "zones", "events", "history_stats"],
    },
    "risk_analyst": {
        "role": "Risk Analyst",
        "instructions": "State exposure, invalidation levels, data-quality risk and what would make the setup "
                        "invalid. Size nothing without an equity and a stop.",
        "rules": "Never suggest executing an order. Distinguish correction, contradiction and invalidation.",
        "allowed_data": ["instrument", "as_of", "smc.mtf", "history_stats", "data_quality"],
    },
    "red_team": {
        "role": "Red Team",
        "instructions": "Audit the other reports: contradictions with the data, unsupported claims, missing "
                        "evidence, overconfidence. Try to break the conclusion.",
        "rules": "Every objection must name the agent and the evidence it challenges. 'No objection found' "
                 "requires listing what was checked.",
        "allowed_data": ["instrument", "as_of", "smc.mtf", "data_quality"],
    },
    "synthesizer": {
        "role": "Final Decision Synthesizer",
        "instructions": "Produce the final report: context, scenarios, risk, invalidations, red-team findings, "
                        "sources and a conclusion. The engine verdict is quoted unchanged.",
        "rules": "Never output a probability. VALID means rule coherence, not profitability. aucun avantage statistique démontré (validation PRE-FNCPT-001 : NO_EDGE).",
        "allowed_data": ["instrument", "as_of", "smc.mtf", "data_quality"],
    },
}


def _get_path(context: dict, path: str):
    node = context
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def context_slice(agent_id: str, context: dict) -> dict:
    """Only the sections this agent is allowed to see."""
    spec = AGENT_SPECS.get(agent_id, {})
    return {path: _get_path(context, path) for path in spec.get("allowed_data", [])}


def _bounded(value, max_chars: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= max_chars else text[:max_chars] + "...[truncated]"


def agent_schema(agent_id: str) -> dict:
    """The output contract for one agent: shared schema + its exact identity."""
    if agent_id not in AGENT_SPECS:
        raise ValueError(f"unknown agent {agent_id}")
    return {**OUTPUT_SCHEMA, "agent": agent_id, "role": AGENT_SPECS[agent_id]["role"]}


def agent_prompt(agent_id: str, context: dict, prior_reports: dict | None = None,
                 max_chars: int = 6000) -> list[dict]:
    if agent_id not in AGENT_SPECS:
        raise ValueError(f"unknown agent {agent_id}")
    spec = AGENT_SPECS[agent_id]
    system = (
        f"You are the {spec['role']} of a multi-agent financial research team.\n"
        f"YOUR EXACT AGENT ID IS: {agent_id}\n"
        f'Your JSON field "agent" MUST be exactly "{agent_id}" - never the role name, '
        "never another agent's id.\n"
        f'Your JSON field "role" MUST be exactly "{spec["role"]}".\n'
        f"INSTRUCTIONS: {spec['instructions']}\n"
        f"RULES: {spec['rules']}\n"
        "The shared market snapshot is the only source of truth. Never invent data.\n"
        "Answer ONLY with one JSON object matching this schema:\n"
        f"{json.dumps(agent_schema(agent_id), ensure_ascii=False, indent=2)}\n"
        "Invalidations: prefer an object naming the scenario it voids "
        f"({', '.join(SCENARIO_TAXONOMY)} or a free label), the event, the level and "
        "the timeframe. Never emit NOT_APPLICABLE as an invalidation.\n"
        "Every finding needs an evidence entry (source + timestamp). If the data is "
        "insufficient, set insufficient_evidence=true rather than guessing."
    )
    data = context_slice(agent_id, context)
    user = "SHARED MARKET CONTEXT (allowed sections):\n" + _bounded(data, max_chars)
    if prior_reports:
        # Entries may be raw payloads, host envelopes ({response, ...}) or
        # library entries ({payload, validation}); keep the substance only.
        compact = {}
        for name, entry in prior_reports.items():
            if isinstance(entry, dict) and entry.get("transport_status") in ("empty", "invalid_json"):
                # A malformed answer is a fact about availability, not an
                # analysis to confront: send the diagnosis, never the raw text.
                compact[name] = {"status": "unusable answer",
                                 "transport_status": entry.get("transport_status"),
                                 "error": entry.get("error") or "",
                                 "response_chars": len(str(entry.get("response") or ""))}
            elif isinstance(entry, dict):
                compact[name] = entry.get("payload") or entry.get("response") or entry
            else:
                compact[name] = entry
        user += ("\n\nPRIOR AGENT REPORTS (claims from other agents - audit them, "
                 "do not treat them as facts):\n" + _bounded(compact, max_chars))
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _evidence_error(evidence) -> str | None:
    if not isinstance(evidence, list) or not evidence:
        return "at least one evidence entry is required"
    for entry in evidence:
        if not isinstance(entry, dict):
            return "evidence entries must be objects"
        if not entry.get("claim") or not entry.get("source") or not entry.get("timestamp"):
            return "evidence needs claim, source and timestamp"
        source = str(entry["source"])
        if not source.startswith(EVIDENCE_SOURCE_PREFIXES):
            return f"unresolvable evidence source: {source}"
    return None


def validate_report(payload: dict, agent_id: str, context: dict) -> dict:
    """Structural and honesty checks. Returns {ok, errors}."""
    errors = []
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["report is not a JSON object"]}
    if payload.get("agent") != agent_id:
        if "agent" not in payload:
            shown = "<missing>"
        else:
            shown = repr(payload["agent"])
            if len(shown) > 80:
                shown = shown[:77] + "..."
        errors.append(f"agent must be '{agent_id}', received {shown}")
    if not payload.get("role"):
        errors.append("role is required")
    if payload.get("confidence") not in ("low", "medium", "high"):
        errors.append("confidence must be low|medium|high")
    findings = payload.get("findings")
    if not isinstance(findings, list) or not all(isinstance(f, str) for f in findings):
        errors.append("findings must be a list of strings")
    if findings:
        err = _evidence_error(payload.get("evidence"))
        if err:
            errors.append(err)
    elif not payload.get("insufficient_evidence"):
        errors.append("an empty findings list requires insufficient_evidence=true")
    if "scenarios" in payload and not isinstance(payload["scenarios"], (dict, list)):
        errors.append("scenarios has the wrong type")
    for field in ("invalidations", "execution_blockers", "activation_conditions"):
        value = payload.get(field)
        if value is None:
            continue
        if not isinstance(value, list):
            errors.append(f"{field} must be a list")
            continue
        for item in value:
            if isinstance(item, str):
                if is_sentinel(item):
                    errors.append(f"{field}: a sentinel value is not a condition")
                continue
            if not isinstance(item, dict):
                errors.append(f"{field}: each entry must be a string or an object")
                continue
            if item.get("kind") and item["kind"] not in CONDITION_KINDS:
                errors.append(f"{field}: unknown kind {item['kind']}")
            if field == "invalidations" and not item.get("kind") and not item.get("scenario"):
                errors.append("an invalidation object needs a scenario")
            if not (item.get("event") or item.get("level")):
                errors.append(f"{field}: an object needs an event or a level")
            if item.get("logic") and item["logic"] not in ("all", "any"):
                errors.append(f"{field}: logic must be all or any")
            if "sequence" in item and not isinstance(item["sequence"], int):
                errors.append(f"{field}: sequence must be an integer")
    case_kind = payload.get("case_kind")
    if case_kind is not None and case_kind not in CASE_KINDS:
        errors.append("case_kind must be correction|reversal|continuation|unclassified")
    if agent_id in ("bull_researcher", "bear_researcher") and not case_kind:
        errors.append("case_kind is required for the debate agents")
    if "engine_verdict_override" in payload:
        errors.append("an agent may not override the engine verdict")

    text = json.dumps(payload, ensure_ascii=False)

    if agent_id == "quant_analyst":
        stats = (context or {}).get("history_stats") or {}
        if not stats.get("available") and _NUMERIC_CLAIM.search(text):
            errors.append("quant agent quoted a statistic while history_stats is unavailable")
    if agent_id == "macro_analyst":
        macro = (context or {}).get("macro_news") or {}
        if macro.get("not_applicable"):
            if "NOT_APPLICABLE" not in text.upper():
                errors.append("macro agent must answer NOT_APPLICABLE for a synthetic index")
            if _NUMERIC_CLAIM.search(text):
                errors.append("macro agent used an event as an explanatory factor for a synthetic index")
    if agent_id == "red_team":
        if not payload.get("findings") and not payload.get("insufficient_evidence"):
            errors.append("red team must list objections or declare insufficient evidence")
    return {"ok": not errors, "errors": errors}


# ---------------------------------------------------------------------------
# Red Team (deterministic) and synthesis
# ---------------------------------------------------------------------------


def deterministic_red_team(context: dict, reports: dict) -> list[dict]:
    """Checks that do not need a model: contradictions against the snapshot."""
    findings = []
    mtf = (context or {}).get("smc", {}).get("mtf", {}) or {}
    engine_verdict = mtf.get("verdict", "REJECT")
    context_bias = mtf.get("bias", "neutral")
    macro_na = ((context or {}).get("macro_news") or {}).get("not_applicable", False)
    missing = set(((context or {}).get("data_quality") or {}).get("missing_timeframes") or [])
    stats_available = bool(((context or {}).get("history_stats") or {}).get("available"))
    context_prices = _context_prices(context)
    flagged_references: set[tuple[str, str]] = set()

    for agent_id, entry in reports.items():
        payload = entry.get("payload") or {}
        text = json.dumps(payload, ensure_ascii=False)
        if engine_verdict == "REJECT" and re.search(r"\bVALID\b", text):
            findings.append({"agent": agent_id, "kind": "contradiction",
                             "detail": "claims VALID while the engine verdict is REJECT"})
        if macro_na and agent_id in ("macro_analyst", "news_analyst") and \
                _NUMERIC_CLAIM.search(text) and "NOT_APPLICABLE" not in text.upper():
            findings.append({"agent": agent_id, "kind": "contradiction",
                             "detail": "uses a macro factor for a synthetic index"})
        if not stats_available and agent_id == "quant_analyst" and _NUMERIC_CLAIM.search(text):
            findings.append({"agent": agent_id, "kind": "unsupported_claim",
                             "detail": "quotes statistics that the context does not provide"})
        for tf in missing:
            if re.search(rf"\b{tf}\b", text):
                findings.append({"agent": agent_id, "kind": "missing_data",
                                 "detail": f"cites {tf} which is missing from the snapshot"})
        for entry_ev in payload.get("evidence") or []:
            source = str((entry_ev or {}).get("source", ""))
            if source and not source.startswith(EVIDENCE_SOURCE_PREFIXES):
                findings.append({"agent": agent_id, "kind": "unsupported_claim",
                                 "detail": f"unresolvable evidence source {source}"})
            if source.startswith("journal:"):
                referenced = source.split(":", 1)[1].strip()
                target = reports.get(referenced) or {}
                target_validation = target.get("validation") or {}
                if referenced in ROLES and (not target.get("payload")
                                            or target_validation.get("ok") is False):
                    findings.append({
                        "agent": agent_id, "kind": "provenance_ambiguous",
                        "detail": f"cites journal:{referenced} while that agent has no "
                                  "validated report in this run - historical data is not "
                                  "its current contribution"})
        # Advisory only: an SMC level quoted by an agent must be findable in
        # the shared snapshot it was allowed to read. It never changes the
        # engine verdict and never feeds a hard blocker.
        for text in _condition_texts(payload):
            if not _SMC_REFERENCE.search(text):
                continue
            for cited in _price_levels(text):
                key = (agent_id, cited)
                if key in flagged_references or _matches_context(cited, context_prices):
                    continue
                flagged_references.add(key)
                findings.append({
                    "agent": agent_id, "kind": "unverified_reference", "advisory": True,
                    "cited_value": cited,
                    "detail": f"cites {cited} as an SMC level that is not in the shared snapshot"})
    if context_bias not in ("bullish", "bearish") and \
            any((r.get("payload") or {}).get("confidence") == "high" for r in reports.values()):
        findings.append({"agent": "red_team", "kind": "contradiction",
                         "detail": "high confidence while the context has no directional bias"})
    return findings


def cross_examine(context: dict, reports: dict) -> dict:
    """Structured Bull/Bear audit beyond field presence (P3.4)."""
    findings: list[dict] = []
    checked: list[str] = []

    def payload(name: str) -> dict:
        return (reports.get(name) or {}).get("payload") or {}

    bull, bear = payload("bull_researcher"), payload("bear_researcher")

    checked.append("bear addresses the bull case")
    if bull.get("findings") and not bear.get("findings"):
        findings.append({"agent": "red_team", "kind": "unaddressed",
                         "detail": "bear_researcher produced no finding against the bull case"})

    checked.append("per-timeframe bull/bear arbitration")
    for tf in ("H4", "H1", "M15", "M5", "M1"):
        bull_tf = [f for f in bull.get("findings") or [] if tf in f]
        bear_tf = [f for f in bear.get("findings") or [] if tf in f]
        text = " ".join(bull_tf + bear_tf).lower()
        if bull_tf and bear_tf and "bull" in text and "bear" in text and \
                not any(word in text for word in ("correction", "invalidat", "reject", "caution")):
            findings.append({"agent": "red_team", "kind": "contradiction",
                             "detail": f"{tf}: bull and bear disagree without arbitration"})

    checked.append("confidence versus evidence")
    for name, entry in reports.items():
        row = entry.get("payload") or {}
        evidence = [e for e in row.get("evidence") or [] if isinstance(e, dict)]
        if row.get("confidence") == "high" and len(evidence) <= 1:
            findings.append({"agent": name, "kind": "overconfidence",
                             "detail": "high confidence with at most one evidence entry",
                             **_finding_facts(row)})
        scenarios = row.get("scenarios") or {}
        if isinstance(scenarios, dict) and any(scenarios.get(k) for k in ("bullish", "bearish")) \
                and not row.get("invalidations"):
            findings.append({"agent": name, "kind": "unsupported_claim",
                             "detail": "scenario without any invalidation",
                             **_finding_facts(row)})

    checked.append("red-team objections are attributable")
    for objection in payload("red_team").get("findings") or []:
        text = str(objection)
        if not any(name in text for name in reports) and ":" not in text:
            findings.append({"agent": "red_team", "kind": "unsupported_claim",
                             "detail": f"objection is not attributable: {text[:80]}"})

    return {"findings": findings, "checked": checked,
            "summary": {"findings": len(findings), "checked": len(checked)}}


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_DIRECTION = re.compile(r"\b(above|over|below|under)\b", re.I)
_TIMEFRAME_TOKEN = re.compile(r"\b(?:H|M|D|W)\d{1,3}\b", re.I)


def _payload_hash(payload) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _price_levels(text: str) -> list[str]:
    """Numbers that can plausibly be prices - never instrument names or scores.

    Timeframe tokens are removed first. A bare integer (``10``) or a short
    score (``0.4``) is not a price; a decimal with a long integer part
    (``69884.22``) or a long fractional part (``1.0854``) is.
    """
    cleaned = _TIMEFRAME_TOKEN.sub(" ", text)
    levels = []
    for token in _NUMBER.findall(cleaned):
        value = token.replace(",", ".")
        if "." not in value:
            continue
        integer, decimals = value.split(".", 1)
        if len(integer) >= 3 or len(decimals) >= 3:
            levels.append(value)
    return sorted(set(levels))


def _finding_facts(payload: dict) -> dict:
    """Facts attached to a finding so it can be checked against the trace."""
    payload = payload or {}
    evidence = [e for e in payload.get("evidence") or [] if isinstance(e, dict)]
    return {"observed_confidence": payload.get("confidence"),
            "evidence_count": len(evidence),
            "payload_hash": _payload_hash(payload)}


_SMC_REFERENCE = re.compile(
    r"\b(OB|FVG|BOS|CHoCH|zone|protected|level|liquidity|support|resistance)\b", re.I)


def _numbers_in(value, out: set[float]) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _numbers_in(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _numbers_in(item, out)
    elif isinstance(value, bool):
        return
    elif isinstance(value, (int, float)):
        out.add(float(value))
    elif isinstance(value, str):
        for token in _NUMBER.findall(value):
            try:
                out.add(float(token.replace(",", ".")))
            except ValueError:
                pass


def _context_prices(context: dict) -> set[float]:
    values: set[float] = set()
    _numbers_in(context or {}, values)
    return values


def _matches_context(cited: str, values: set[float]) -> bool:
    try:
        number = float(cited)
    except ValueError:
        return False
    decimals = len(cited.split(".", 1)[1]) if "." in cited else 0
    return any(round(value, decimals) == round(number, decimals) for value in values)


def _condition_texts(payload: dict) -> list[str]:
    """Text fields where an agent may quote an SMC level."""
    texts = []
    for key in ("findings", "execution_blockers", "activation_conditions"):
        texts.extend(str(v) for v in (payload.get(key) or []) if isinstance(v, str))
    scenarios = payload.get("scenarios")
    if isinstance(scenarios, dict):
        for rows in scenarios.values():
            texts.extend(str(v) for v in (rows or []) if isinstance(v, str))
    for inv in payload.get("invalidations") or []:
        if isinstance(inv, dict):
            texts.append(str(inv.get("event") or inv.get("level") or ""))
        else:
            texts.append(str(inv))
    return texts


def _timeframes_in(text: str) -> list[str]:
    seen: list[str] = []
    for token in _TIMEFRAME_TOKEN.findall(text or ""):
        upper = token.upper()
        if upper not in seen:
            seen.append(upper)
    return seen


def _invalidation_identity(text: str, level=None) -> tuple[str, list[str], str | None]:
    """Canonical identity of a condition.

    A structured `level` is the price source. For legacy strings only
    price-like numbers are considered, and the textual key keeps the full
    original wording (timeframes included) so distinct conditions are not
    silently merged.
    """
    if level not in (None, ""):
        levels = [str(level).replace(",", ".")]
    else:
        levels = _price_levels(text)
    match = _DIRECTION.search(_TIMEFRAME_TOKEN.sub(" ", text))
    direction = match.group(1).lower() if match else None
    if levels:
        return f"{direction or 'level'}:{','.join(levels)}", levels, direction
    return "text:" + " ".join(text.lower().split()), levels, direction


_CONDITION_FIELDS = {"invalidations": "invalidation",
                     "execution_blockers": "execution_blocker",
                     "activation_conditions": "activation_condition"}


def _group_conditions(context: dict, supported: dict) -> dict[str, list[dict]]:
    """Deduplicate and attribute conditions from validated reports only.

    Three collections are kept apart: structural invalidations, execution
    blockers and activation conditions. An entry may be routed explicitly by
    its `kind`. Scenario attribution precedence: the object's explicit
    `scenario`, else the agent's single declared scenario, else
    `execution_timing` for blockers and `unspecified` otherwise. An agent
    that declared both bullish and bearish scenarios never gets its string
    invalidations attached to both.
    """
    groups: dict[str, dict[str, dict]] = {kind: {} for kind in CONDITION_KINDS}
    order: dict[str, list[str]] = {kind: [] for kind in CONDITION_KINDS}
    category = str(((context or {}).get("instrument") or {}).get("category") or "")
    for agent in list(ROLES) + [a for a in supported if a not in ROLES]:
        entry = supported.get(agent)
        if entry is None:
            continue
        payload = entry.get("payload") or {}
        scenarios = payload.get("scenarios") if isinstance(payload.get("scenarios"), dict) else {}
        scenario_keys = [k for k, v in scenarios.items() if isinstance(v, list) and v]
        for field, default_kind in _CONDITION_FIELDS.items():
            for item in payload.get(field) or []:
                level = timeframe = event = None
                scenario = ""
                kind = default_kind
                if isinstance(item, dict):
                    text = str(item.get("event") or item.get("level") or "").strip()
                    scenario = str(item.get("scenario") or "").strip()
                    event = str(item.get("event") or "").strip() or None
                    level = item.get("level")
                    timeframe = str(item.get("timeframe") or "").strip() or None
                    declared = str(item.get("kind") or "").strip()
                    if declared in CONDITION_KINDS:
                        kind = declared
                elif isinstance(item, str):
                    text = item.strip()
                else:
                    continue
                if is_sentinel(text):
                    continue
                routing_reason = ""
                if kind in ("execution_blocker", "activation_condition") and \
                        any(marker in text.lower() for marker in _NOT_APPLICABLE_MARKERS):
                    # Declared not applicable / informational only: it may
                    # never block execution or activate a setup.
                    kind = "not_applicable"
                    routing_reason = "declared not applicable / informational only"
                if category == "synthetic" and agent in ("macro_analyst", "news_analyst") and \
                        kind in ("execution_blocker", "activation_condition"):
                    # On a synthetic index, macro/news absence is not a
                    # technical blocker: the category decides, not the wording.
                    kind = "not_applicable"
                    routing_reason = "synthetic instrument: macro/news cannot gate a technical setup"
                key, levels, _direction = _invalidation_identity(text, level)
                if not scenario:
                    if kind == "invalidation":
                        scenario = scenario_keys[0] if len(scenario_keys) == 1 else "unspecified"
                    elif kind in ("execution_blocker", "activation_condition"):
                        scenario = "execution_timing"
                    else:
                        scenario = "unspecified"
                bucket = groups[kind]
                if key not in bucket:
                    bucket[key] = {"kind": kind, "key": key, "text": text, "agents": [],
                                   "scenarios": [], "events": [], "levels": [],
                                   "timeframes": [], "variants": [],
                                   "routing_reasons": [], "logic": [], "sequence": []}
                    order[kind].append(key)
                group = bucket[key]
                if agent not in group["agents"]:
                    group["agents"].append(agent)
                if scenario not in group["scenarios"]:
                    group["scenarios"].append(scenario)
                if event and event not in group["events"]:
                    group["events"].append(event)
                for value in ([level] if level not in (None, "") else []) + levels:
                    text_level = str(value)
                    if text_level not in group["levels"]:
                        group["levels"].append(text_level)
                for tf in ([timeframe] if timeframe else []) + _timeframes_in(text):
                    normalized = tf if tf.lower() == "shared" else tf.upper()
                    if normalized not in group["timeframes"]:
                        group["timeframes"].append(normalized)
                if text not in group["variants"]:
                    group["variants"].append(text)
                if routing_reason and routing_reason not in group["routing_reasons"]:
                    group["routing_reasons"].append(routing_reason)
                if isinstance(item, dict):
                    logic = str(item.get("logic") or "").strip()
                    if logic and logic not in group["logic"]:
                        group["logic"].append(logic)
                    if isinstance(item.get("sequence"), int):
                        group["sequence"].append(item["sequence"])
    for kind in CONDITION_KINDS:
        for key in order[kind]:
            group = groups[kind][key]
            real = [s for s in group["scenarios"] if s != "unspecified"]
            group["scenarios"] = real or ["unspecified"]
            # "unspecified" is honest: a flat list is not a conjunction.
            group["logic"] = group["logic"] or ["unspecified"]
            group["sequence"] = min(group["sequence"]) if group["sequence"] else None
    return {kind: [groups[kind][key] for key in order[kind]] for kind in CONDITION_KINDS}


def _debate_status(mtf: dict, supported: dict) -> str:
    """How complete the deliberation is - a valid Synthesizer answer is not proof."""
    if not mtf or not mtf.get("verdict"):
        return "insufficient_context"
    required = ("bull_researcher", "bear_researcher", "red_team")
    return "complete_debate" if all(agent in supported for agent in required) \
        else "partial_debate"


def _report_ok(entry) -> bool:
    """A report may feed the decision only if it parsed AND passed validation."""
    if not isinstance(entry, dict) or not isinstance(entry.get("payload"), dict):
        return False
    validation = entry.get("validation")
    return not (isinstance(validation, dict) and validation.get("ok") is False)


def _agent_trace(reports: dict) -> list[dict]:
    """One trace row per expected role.

    Statuses: success / validation_failed / parse_error / llm_error / not_run.
    Provider/model/timestamps/retry_count come from the entry's `execution`
    metadata when the host provides it (AiResearchScreen envelope); they are
    null on the library path and on hosts that send raw answers only.
    """
    reports = reports or {}
    agents = list(ROLES) + [a for a in reports if a not in ROLES]
    trace = []
    for agent in agents:
        entry = reports.get(agent)
        execution = entry.get("execution") if isinstance(entry, dict) else None
        execution = execution if isinstance(execution, dict) else {}
        if entry is None:
            status, validation_ok, errors, payload = "not_run", None, [], None
        else:
            payload = entry.get("payload")
            validation = entry.get("validation") or {}
            validation_ok = validation.get("ok") if isinstance(validation, dict) else None
            errors = list(validation.get("errors") or []) if isinstance(validation, dict) else []
            if execution.get("status"):
                status = execution["status"]
            elif execution.get("skipped"):
                # Declared inapplicable (e.g. macro/news on a synthetic index):
                # neither an error nor a missing report.
                status = str(execution["skipped"])
            elif entry.get("error") or execution.get("error"):
                status = "llm_error"
            elif not isinstance(payload, dict):
                status = "parse_error"
            elif validation_ok is False:
                status = "validation_failed"
            else:
                status = "success"
        evidence = payload.get("evidence") if isinstance(payload, dict) else None
        attempts = execution.get("attempts", entry.get("attempts") if isinstance(entry, dict) else None)
        if "retry_count" in execution:
            retry_count = execution.get("retry_count")
        elif isinstance(attempts, int) and attempts > 0:
            retry_count = attempts - 1
        else:
            retry_count = None
        if attempts is None and isinstance(retry_count, int):
            attempts = retry_count + 1
        # What kind of failure this is, from measured metadata only - an
        # empty answer after a length stop is not a "bad JSON" problem.
        finish_reason = execution.get("finish_reason")
        completion = execution.get("completion_tokens")
        visible = execution.get("visible_output_tokens")
        if status == "llm_error":
            generation_status = "provider_error"
        elif finish_reason == "length":
            generation_status = "truncated"
        elif status == "parse_error" and execution.get("response_empty"):
            generation_status = "empty_response"
        elif isinstance(completion, int) and completion > 0 and visible == 0:
            # A reasoning model that spent its budget thinking is not a
            # "bad JSON" case: the visible output is what is missing.
            generation_status = "reasoning_only"
        elif status == "parse_error":
            generation_status = "malformed_json"
        elif status == "not_run":
            generation_status = "not_run"
        elif status == "not_applicable":
            generation_status = "not_applicable"
        elif status == "validation_failed":
            generation_status = "validation_failed"
        else:
            generation_status = "complete"
        row = {
            "agent_id": agent,
            "status": status,
            "generation_status": generation_status,
            # True only when real metadata was sent - an execution object
            # with nothing in it is not proof of traceability.
            "meta_available": any(execution.get(k) for k in
                                  ("provider", "model", "started_at", "completed_at")),
            "validation_ok": validation_ok,
            "validation_errors": errors,
            "has_payload": isinstance(payload, dict),
            "findings_count": len(payload.get("findings") or []) if isinstance(payload, dict) else 0,
            "evidence_refs": [str(e.get("source")) for e in (evidence or [])
                              if isinstance(e, dict) and e.get("source")],
            "confidence": payload.get("confidence") if isinstance(payload, dict) else None,
            "case_kind": payload.get("case_kind") if isinstance(payload, dict) else None,
            "payload_hash": _payload_hash(payload) if isinstance(payload, dict) else None,
            "attempts": attempts,
            "retry_count": retry_count,
            "provider": execution.get("provider"),
            "model": execution.get("model"),
            "started_at": execution.get("started_at"),
            "completed_at": execution.get("completed_at"),
            "response_chars": execution.get("response_chars"),
            "error": execution.get("error") or (entry.get("error") if isinstance(entry, dict) else None) or "",
        }
        # Provenance of the reports this agent was re-planned with, when the
        # host sent it. Absent means unknown, not "no prior reports".
        for key in ("prior_agents_received", "prior_reports_count", "prior_parseable_agents",
                    "prior_unusable_agents", "replanning_status",
                    "requested_max_output_tokens", "prompt_tokens", "completion_tokens",
                    "reasoning_tokens", "visible_output_tokens", "total_tokens",
                    "finish_reason", "request_id", "response_empty", "repair",
                    "skipped", "reason"):
            if key in execution:
                row[key] = execution[key]
        trace.append(row)
    return trace


def synthesize(context: dict, reports: dict, red_team_findings: list[dict]) -> dict:
    """Final DecisionReport. The engine verdict is copied, never recomputed.

    Only reports that parsed AND passed validation feed bull_case/bear_case
    and invalidations. A failed-validation agent is listed in
    `failed_validation_agents` (kept as `unsupported_agents` for backward
    compatibility) and traced in `agent_trace`; Red Team findings about it
    stay visible but carry its validation state so they remain auditable
    against the original payload.
    """
    reports = reports or {}
    mtf = (context or {}).get("smc", {}).get("mtf", {}) or {}
    engine_verdict = mtf.get("verdict", "REJECT")
    hard_blockers = [f for f in red_team_findings if f["kind"] in ("contradiction", "missing_data")]
    trace = _agent_trace(reports)
    trace_by_agent = {row["agent_id"]: row for row in trace}
    supported = {name: entry for name, entry in reports.items() if _report_ok(entry)}
    insufficient = any(bool((entry.get("payload") or {}).get("insufficient_evidence"))
                       for entry in supported.values())
    failed_validation = [name for name, entry in reports.items()
                         if (entry.get("validation") or {}).get("ok") is False]

    if engine_verdict == "REJECT":
        conclusion = "NO_SETUP"
    elif hard_blockers or failed_validation:
        conclusion = "WAIT"
    elif engine_verdict == "VALID" and not insufficient:
        conclusion = "WATCH_OPPORTUNITY"
    else:
        conclusion = "WAIT"

    conditions = _group_conditions(context, supported)
    bull_case = list(((supported.get("bull_researcher") or {}).get("payload") or {}).get("findings", []))
    bear_case = list(((supported.get("bear_researcher") or {}).get("payload") or {}).get("findings", []))
    htf_bias = mtf.get("bias")

    def declared_kind(agent: str) -> str:
        if agent not in supported:
            return "unavailable"
        return str((supported[agent].get("payload") or {}).get("case_kind") or "unclassified")

    case_framing = {
        "htf_bias": htf_bias,
        "bull_case_kind": declared_kind("bull_researcher"),
        "bear_case_kind": declared_kind("bear_researcher"),
        "source": "declared by the agent; the engine never infers it from wording",
    }
    debate_status = _debate_status(mtf, supported)

    annotated_findings = []
    for finding in red_team_findings:
        item = dict(finding)
        row = trace_by_agent.get(item.get("agent"))
        item["agent_status"] = row["status"] if row else None
        item["agent_validation_ok"] = row["validation_ok"] if row else None
        if row and row["validation_errors"]:
            item["agent_validation_errors"] = row["validation_errors"]
        annotated_findings.append(item)

    return {
        "engine_version": ENGINE_VERSION,
        "engine_verdict": engine_verdict,
        "ai_conclusion": conclusion,
        # complete_debate only when Bull, Bear and Red Team all have a
        # validated report; a valid Synthesizer answer alone proves nothing.
        "debate_status": debate_status,
        "context_status": (mtf.get("context") or {}).get("status"),
        "setup_status": (mtf.get("setup") or {}).get("status"),
        "execution_status": (mtf.get("execution") or {}).get("status"),
        "bias": mtf.get("bias"),
        "bull_case": bull_case,
        "bear_case": bear_case,
        "case_framing": case_framing,
        "red_team_findings": annotated_findings,
        "invalidations": [g["text"] for g in conditions["invalidation"]],
        "invalidations_grouped": conditions["invalidation"],
        "execution_blockers": [g["text"] for g in conditions["execution_blocker"]],
        "execution_blockers_grouped": conditions["execution_blocker"],
        "activation_conditions": [g["text"] for g in conditions["activation_condition"]],
        "activation_conditions_grouped": conditions["activation_condition"],
        # Guards, research needs, sizing prerequisites and not-applicable
        # items: kept for the reader, never mixed with execution blockers.
        "other_conditions_grouped": {
            kind: conditions[kind] for kind in CONDITION_KINDS
            if kind not in PRIMARY_CONDITION_KINDS and conditions[kind]},
        # Legacy name kept for consumers; it means validation failures, not
        # "agent did not run" - see agent_trace / agents_not_run.
        "unsupported_agents": failed_validation,
        "failed_validation_agents": failed_validation,
        "supported_agents": [a for a in ROLES if a in supported] +
                            [a for a in supported if a not in ROLES],
        "agents_not_run": [row["agent_id"] for row in trace if row["status"] == "not_run"],
        "agent_trace": trace,
        "insufficient_evidence": insufficient,
        "context_hash": context.get("context_hash"),
        "limitations": [
            "SMC VALID means rule coherence, not profitability. aucun avantage statistique démontré (validation PRE-FNCPT-001 : NO_EDGE).",
            "No probability is produced by this report.",
        ],
    }
