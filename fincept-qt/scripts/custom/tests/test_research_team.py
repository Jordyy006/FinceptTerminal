"""Research team: agent scopes, report validation, Red Team, budgets."""

import json
import sys

from _harness import run

from agent_engine import (AGENT_SPECS, ROLES, agent_prompt, context_slice, cross_examine,
                          deterministic_red_team, synthesize, validate_report)
from research_team import (ResearchConfig, plan_research, run_research, team_config)


def ctx(verdict="CAUTION", bias="bearish", macro_na=False, stats=True, missing=None):
    return {
        "context_hash": "hash123",
        "as_of": "2026-01-01T00:00:00Z",
        "instrument": {"symbol": "Volatility 75 Index",
                       "category": "synthetic" if macro_na else "fx"},
        "smc": {"mtf": {"verdict": verdict, "bias": bias,
                        "context": {"status": "VALID"}, "setup": {"status": "CAUTION"},
                        "execution": {"status": "CAUTION"}},
                "per_timeframe": {"H4": {"bias": bias, "last_event": None}}},
        "history_stats": ({"available": True, "trades": 10, "win_rate": 0.5}
                          if stats else {"available": False}),
        "macro_news": {"not_applicable": macro_na, "news": [], "macro": []},
        "data_quality": {"missing_timeframes": missing or []},
        "zones": {}, "events": {}, "volatility": {},
    }


def report(agent, **over):
    base = {
        "agent": agent, "role": AGENT_SPECS[agent]["role"],
        "findings": ["structure baissière confirmée sur H4"],
        "evidence": [{"claim": "structure", "source": "datahub:smc:analysis",
                      "timestamp": "2026-01-01T00:00:00Z"}],
        "scenarios": {"bullish": [], "bearish": []},
        "invalidations": [], "confidence": "medium", "insufficient_evidence": False,
        "case_kind": "unclassified",
    }
    base.update(over)
    return base


def fake_llm(agent, messages):
    if agent == "macro_analyst":
        return json.dumps(report(agent, findings=["NOT_APPLICABLE: synthetic index"]))
    return json.dumps(report(agent))


# ---------------------------------------------------------------------------
# Catalogue and scoping
# ---------------------------------------------------------------------------


def test_catalog_has_ten_unique_agents():
    assert ROLES == ("market_context", "smc_analyst", "quant_analyst", "macro_analyst",
                     "news_analyst", "bull_researcher", "bear_researcher", "risk_analyst",
                     "red_team", "synthesizer")
    assert len({AGENT_SPECS[a]["role"] for a in ROLES}) == 10
    assert all(AGENT_SPECS[a]["allowed_data"] for a in ROLES)


def test_data_scope_is_enforced():
    context = ctx()
    quant = context_slice("quant_analyst", context)
    assert set(quant) == {"instrument", "as_of", "history_stats"}
    smc = context_slice("smc_analyst", context)
    assert "smc.per_timeframe" in smc and "history_stats" not in smc
    assert "macro_news" not in smc


def test_prompt_contains_schema_and_scope():
    messages = agent_prompt("smc_analyst", ctx())
    assert messages[0]["role"] == "system" and messages[1]["role"] == "user"
    joined = messages[0]["content"] + messages[1]["content"]
    assert "OUTPUT_SCHEMA" not in joined  # the schema itself is inlined as JSON
    assert "\"insufficient_evidence\"" in joined
    assert "smc" in messages[1]["content"]
    assert "history_stats" not in messages[1]["content"]


def test_macro_prompt_carries_not_applicable():
    messages = agent_prompt("macro_analyst", ctx(macro_na=True))
    assert "NOT_APPLICABLE" in (messages[0]["content"] + messages[1]["content"])


def test_every_prompt_states_its_exact_identity():
    """Each of the ten prompts must name its own agent id, not a generic role."""
    for agent in ROLES:
        system = agent_prompt(agent, ctx())[0]["content"]
        role = AGENT_SPECS[agent]["role"]
        assert f"YOUR EXACT AGENT ID IS: {agent}" in system, agent
        assert f'"agent": "{agent}"' in system, agent
        assert f'"role": "{role}"' in system, agent
        assert "<one of the roles>" not in system, agent


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_valid_report_passes():
    assert validate_report(report("smc_analyst"), "smc_analyst", ctx()) == {"ok": True, "errors": []}


def test_structural_errors():
    bad = validate_report(report("smc_analyst", confidence="certain"),
                          "smc_analyst", ctx())
    assert bad["ok"] is False
    assert any("confidence" in e for e in bad["errors"])

    wrong_agent = validate_report(report("smc_analyst"), "risk_analyst", ctx())
    assert any("agent must be" in e for e in wrong_agent["errors"])
    assert any("received 'smc_analyst'" in e for e in wrong_agent["errors"]), wrong_agent
    missing = report("smc_analyst")
    missing.pop("agent")
    missing_errors = validate_report(missing, "smc_analyst", ctx())["errors"]
    assert any("received <missing>" in e for e in missing_errors), missing_errors

    no_evidence = validate_report(report("smc_analyst", evidence=[]), "smc_analyst", ctx())
    assert any("evidence" in e for e in no_evidence["errors"])

    bad_source = validate_report(
        report("smc_analyst", evidence=[{"claim": "c", "source": "trust me",
                                         "timestamp": "2026-01-01T00:00:00Z"}]),
        "smc_analyst", ctx())
    assert any("unresolvable" in e for e in bad_source["errors"])

    empty = validate_report(report("smc_analyst", findings=[]), "smc_analyst", ctx())
    assert any("insufficient_evidence" in e for e in empty["errors"])


def test_quant_cannot_invent_statistics():
    result = validate_report(report("quant_analyst", findings=["win rate 63%"]),
                             "quant_analyst", ctx(stats=False))
    assert result["ok"] is False
    assert any("statistic" in e for e in result["errors"])
    allowed = validate_report(report("quant_analyst", findings=["win rate 50% from the journal"]),
                              "quant_analyst", ctx(stats=True))
    assert allowed["ok"] is True


def test_macro_must_answer_not_applicable_for_synthetic():
    bad = validate_report(report("macro_analyst", findings=["CPI supports a bullish move"]),
                          "macro_analyst", ctx(macro_na=True))
    assert bad["ok"] is False
    good = validate_report(report("macro_analyst", findings=["NOT_APPLICABLE for a synthetic index"]),
                           "macro_analyst", ctx(macro_na=True))
    assert good["ok"] is True


# ---------------------------------------------------------------------------
# Red Team and synthesis
# ---------------------------------------------------------------------------


def test_red_team_detects_contradictions_and_missing_data():
    reports = {
        "bull_researcher": {"payload": report("bull_researcher", findings=["VALID setup"], confidence="high")},
        "macro_analyst": {"payload": report("macro_analyst", findings=["2% CPI surprise"])},
        "smc_analyst": {"payload": report("smc_analyst", findings=["M1 trigger present"])},
        "quant_analyst": {"payload": report("quant_analyst", findings=["profit factor 2.1"])},
    }
    findings = deterministic_red_team(ctx(verdict="REJECT", macro_na=True, stats=False, missing=["M1"]),
                                      reports)
    kinds = {(f["agent"], f["kind"]) for f in findings}
    assert ("bull_researcher", "contradiction") in kinds
    assert ("macro_analyst", "contradiction") in kinds
    assert ("smc_analyst", "missing_data") in kinds
    assert ("quant_analyst", "unsupported_claim") in kinds


def test_synthesizer_never_contradicts_the_engine():
    reports = {"bull_researcher": {"payload": report("bull_researcher", findings=["VALID"]),
                                   "validation": {"ok": True}}}
    rejected = synthesize(ctx(verdict="REJECT"), reports, [])
    assert rejected["engine_verdict"] == "REJECT"
    assert rejected["ai_conclusion"] == "NO_SETUP"


def test_synthesizer_valid_without_blockers_is_watch_only():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    result = synthesize(ctx(verdict="VALID"), reports, [])
    assert result["ai_conclusion"] == "WATCH_OPPORTUNITY"
    assert any("not profitability" in limit for limit in result["limitations"])


def test_synthesizer_valid_with_red_team_blocker_waits():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    result = synthesize(ctx(verdict="VALID"), reports,
                        [{"agent": "bull_researcher", "kind": "contradiction", "detail": "x"}])
    assert result["ai_conclusion"] == "WAIT"


def test_synthesizer_insufficient_evidence_waits():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["quant_analyst"]["payload"]["insufficient_evidence"] = True
    result = synthesize(ctx(verdict="VALID"), reports, [])
    assert result["ai_conclusion"] == "WAIT"


def test_synthesizer_ignores_failed_validation_reports():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["bull_researcher"] = {
        "payload": report("bull_researcher", findings=["UNSAFE bull claim"],
                          invalidations=["loss of 4946.535"]),
        "validation": {"ok": False,
                       "errors": ["evidence needs claim, source and timestamp"]},
    }
    reports["bear_researcher"] = {
        "payload": report("bear_researcher", findings=["bear case"],
                          scenarios={"bullish": [], "bearish": ["local rejection"]},
                          invalidations=["acceptance above 5012.948"]),
        "validation": {"ok": True, "errors": []},
    }
    result = synthesize(ctx(verdict="CAUTION"), reports, [])
    assert result["bull_case"] == []
    assert result["bear_case"] == ["bear case"]
    assert "bull_researcher" in result["failed_validation_agents"]
    assert "bull_researcher" in result["unsupported_agents"]  # legacy alias
    trace = {row["agent_id"]: row for row in result["agent_trace"]}
    assert trace["bull_researcher"]["status"] == "validation_failed"
    assert trace["bull_researcher"]["validation_errors"] == [
        "evidence needs claim, source and timestamp"]
    assert all("4946.535" not in text for text in result["invalidations"])


def test_synthesizer_deduplicates_and_groups_invalidations():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["bull_researcher"]["payload"].update(
        findings=["bull"], scenarios={"bullish": ["continuation"], "bearish": []},
        invalidations=["Loss of 4946.535", "loss of 4946.535 "])
    reports["risk_analyst"]["payload"].update(
        findings=["risk"], scenarios={"bullish": ["continuation"], "bearish": []},
        invalidations=["loss of 4946.535"])
    reports["bear_researcher"]["payload"].update(
        findings=["bear"], scenarios={"bullish": [], "bearish": ["local rejection"]},
        invalidations=["acceptance above 5012.948"])
    result = synthesize(ctx(), reports, [])
    assert result["invalidations"].count("Loss of 4946.535") == 1
    grouped = {g["text"]: g for g in result["invalidations_grouped"]}
    assert grouped["Loss of 4946.535"]["agents"] == ["bull_researcher", "risk_analyst"]
    assert grouped["Loss of 4946.535"]["scenarios"] == ["bullish"]
    assert grouped["acceptance above 5012.948"]["agents"] == ["bear_researcher"]
    assert grouped["acceptance above 5012.948"]["scenarios"] == ["bearish"]


def test_synthesizer_annotates_red_team_findings_with_validation_state():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["macro_analyst"] = {
        "payload": report("macro_analyst", confidence="high"),  # one evidence entry
        "validation": {"ok": False,
                       "errors": ["macro agent must answer NOT_APPLICABLE for a synthetic index"]},
    }
    findings = cross_examine(ctx(macro_na=True), reports)["findings"]
    assert any(f.get("kind") == "overconfidence" and f.get("agent") == "macro_analyst"
               for f in findings), findings
    result = synthesize(ctx(macro_na=True), reports, findings)
    annotated = [f for f in result["red_team_findings"]
                 if f.get("kind") == "overconfidence" and f.get("agent") == "macro_analyst"]
    assert annotated, result["red_team_findings"]
    assert annotated[0]["agent_validation_ok"] is False
    assert annotated[0]["agent_status"] == "validation_failed"
    assert "NOT_APPLICABLE" in annotated[0]["agent_validation_errors"][0]


def test_engine_version_is_reported_by_plan_and_decision():
    from agent_engine import ENGINE_VERSION

    assert plan_research(ctx())["engine_version"] == ENGINE_VERSION
    assert synthesize(ctx(), {}, [])["engine_version"] == ENGINE_VERSION


def test_invalidation_contract_accepts_objects_and_rejects_sentinels():
    good = report("smc_analyst", invalidations=[
        {"scenario": "bearish_continuation", "event": "break above protected level",
         "level": 69884.22, "timeframe": "H4"}])
    assert validate_report(good, "smc_analyst", ctx())["ok"] is True
    no_scenario = report("smc_analyst", invalidations=[{"event": "break above"}])
    assert any("scenario" in e for e in
               validate_report(no_scenario, "smc_analyst", ctx())["errors"])
    sentinel = report("smc_analyst", invalidations=["NOT_APPLICABLE"])
    assert any("sentinel" in e for e in
               validate_report(sentinel, "smc_analyst", ctx())["errors"])


def test_synthesizer_filters_sentinels_and_merges_paraphrases():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["bull_researcher"]["payload"].update(
        findings=["bull"], scenarios={"bullish": ["x"], "bearish": ["y"]},
        invalidations=["NOT_APPLICABLE", "Break above protected level 69884.22"])
    reports["bear_researcher"]["payload"].update(
        findings=["bear"], scenarios={"bullish": [], "bearish": ["local rejection"]},
        invalidations=["Close above protected_level 69884.22",
                       {"scenario": "bearish_invalidation", "event": "acceptance above supply",
                        "level": 69884.22, "timeframe": "H4"}])
    result = synthesize(ctx(), reports, [])
    assert all("NOT_APPLICABLE" not in text for text in result["invalidations"])
    group = next(g for g in result["invalidations_grouped"] if "69884.22" in g["levels"])
    assert len(group["variants"]) == 3, group
    assert group["agents"] == ["bull_researcher", "bear_researcher"]
    # bull declared both scenarios -> unspecified, dropped when a real
    # scenario exists; bear declared one; the object is explicit.
    assert set(group["scenarios"]) == {"bearish", "bearish_invalidation"}, group
    assert group["timeframes"] == ["H4"]


def test_plan_with_prior_feeds_other_reports_to_red_team():
    prior = {"bull_researcher": {"payload": report("bull_researcher",
                                                   findings=["H4 support holds"]),
                                 "validation": {"ok": True}}}
    plan = plan_research(ctx(), agents=["red_team"], prior=prior)
    assert [a["agent"] for a in plan["agents"]] == ["red_team"]
    user = plan["agents"][0]["messages"][1]["content"]
    assert "PRIOR AGENT REPORTS" in user
    assert "H4 support holds" in user
    assert "bull_researcher" in user


def test_case_framing_uses_the_declared_case_kind():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["bull_researcher"]["payload"]["case_kind"] = "correction"
    reports["bear_researcher"]["payload"]["case_kind"] = "continuation"
    result = synthesize(ctx(bias="bearish"), reports, [])
    assert result["case_framing"]["htf_bias"] == "bearish"
    assert result["case_framing"]["bull_case_kind"] == "correction"
    assert result["case_framing"]["bear_case_kind"] == "continuation"
    assert "declared" in result["case_framing"]["source"]


def test_case_kind_is_required_for_debate_agents():
    missing = validate_report(report("bull_researcher", case_kind=None),
                              "bull_researcher", ctx())
    assert any("case_kind is required" in e for e in missing["errors"]), missing
    invalid = validate_report(report("bear_researcher", case_kind="maybe"),
                              "bear_researcher", ctx())
    assert any("case_kind must be" in e for e in invalid["errors"]), invalid


def test_level_identity_ignores_timeframe_digits():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["risk_analyst"]["payload"]["invalidations"] = [
        "H4 closes below 120990.49", "H1 closes above 121516.87",
        "M1/M5 reclaim above 121543.2"]
    grouped = synthesize(ctx(), reports, [])["invalidations_grouped"]
    by_text = {g["text"]: g for g in grouped}
    assert by_text["H4 closes below 120990.49"]["levels"] == ["120990.49"]
    assert by_text["H1 closes above 121516.87"]["levels"] == ["121516.87"]
    assert by_text["M1/M5 reclaim above 121543.2"]["levels"] == ["121543.2"]
    assert len(grouped) == 3, grouped


def test_structured_level_is_the_price_source():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["smc_analyst"]["payload"]["invalidations"] = [
        {"scenario": "bearish_invalidation", "event": "H4 closes above supply",
         "level": 121408.09, "timeframe": "H4"}]
    group = synthesize(ctx(), reports, [])["invalidations_grouped"][0]
    assert group["levels"] == ["121408.09"], group
    assert group["key"] == "above:121408.09", group


def test_conditions_are_separated_into_three_collections():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["smc_analyst"]["payload"].update(
        findings=["structure"],
        invalidations=["Break below 100.0"],
        execution_blockers=["M1 trigger direction continues to not match H4 context"],
        activation_conditions=[{"event": "M5 reclaim above 101.0", "level": 101.0,
                                "scenario": "execution_timing"}])
    result = synthesize(ctx(), reports, [])
    assert result["invalidations"] == ["Break below 100.0"]
    assert result["execution_blockers"] == [
        "M1 trigger direction continues to not match H4 context"]
    assert result["activation_conditions"] == ["M5 reclaim above 101.0"]
    assert all(g["kind"] == "invalidation" for g in result["invalidations_grouped"])
    assert result["execution_blockers_grouped"][0]["scenarios"] == ["execution_timing"]
    assert result["activation_conditions_grouped"][0]["scenarios"] == ["execution_timing"]


def test_quant_prompt_requires_insufficient_evidence_without_history():
    system = agent_prompt("quant_analyst", ctx(stats=False))[0]["content"]
    assert "insufficient_evidence=true" in system
    assert "cite NO statistic" in system


def test_findings_carry_checkable_payload_facts():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["macro_analyst"]["payload"].update(confidence="high")  # one evidence entry
    findings = cross_examine(ctx(), reports)["findings"]
    over = next(f for f in findings if f["kind"] == "overconfidence"
                and f["agent"] == "macro_analyst")
    result = synthesize(ctx(), reports, findings)
    trace = {row["agent_id"]: row for row in result["agent_trace"]}
    assert over["observed_confidence"] == trace["macro_analyst"]["confidence"] == "high"
    assert over["evidence_count"] == 1
    assert over["payload_hash"] == trace["macro_analyst"]["payload_hash"]


def test_prior_compaction_demotes_unusable_answers():
    prior = {"smc_analyst": {"response": "{broken json", "transport_status": "invalid_json",
                             "error": "", "provider": "p"},
             "bull_researcher": {"response": '{"agent": "bull_researcher"}'}}
    messages = agent_prompt("red_team", ctx(), prior_reports=prior)
    user = messages[1]["content"]
    assert "unusable answer" in user
    assert "{broken json" not in user
    assert "bull_researcher" in user


def test_condition_identity_ignores_instrument_and_score_numbers():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["news_analyst"]["payload"]["execution_blockers"] = [
        "Shared snapshot includes instrument rules for Jump 10 Index.",
        "Alignment is only 0.6 on M5 and M1."]
    result = synthesize(ctx(), reports, [])
    grouped = result["execution_blockers_grouped"]
    assert all("10" not in g["levels"] and "0.6" not in g["levels"] for g in grouped), grouped
    assert grouped[0]["timeframes"] == []
    # Timeframes stay in the textual key instead of being silently dropped.
    assert "Jump 10 Index" in grouped[0]["key"] or "jump 10 index" in grouped[0]["key"]
    assert grouped[1]["timeframes"] == ["M5", "M1"], grouped[1]


def test_not_applicable_cannot_block_execution():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["macro_analyst"]["payload"]["execution_blockers"] = [
        "Macro layer is intentionally non-contributory for this synthetic index."]
    reports["news_analyst"]["payload"]["execution_blockers"] = [
        "No news catalyst; synthetic-index news is informational only."]
    result = synthesize(ctx(macro_na=True), reports, [])
    assert result["execution_blockers"] == [], result
    assert len(result["other_conditions_grouped"]["not_applicable"]) == 2


def test_attempts_and_meta_availability_are_measured():
    reports = {"bull_researcher": {"payload": report("bull_researcher"),
                                   "validation": {"ok": True},
                                   "execution": {"retry_count": 0}},
               "red_team": {"payload": report("red_team"), "validation": {"ok": True},
                            "execution": {"provider": "p", "model": "m",
                                          "retry_count": 1}}}
    trace = {row["agent_id"]: row for row in synthesize(ctx(), reports, [])["agent_trace"]}
    assert trace["bull_researcher"]["attempts"] == 1
    assert trace["bull_researcher"]["meta_available"] is False
    assert trace["red_team"]["attempts"] == 2
    assert trace["red_team"]["meta_available"] is True


def test_debate_status_reports_real_completeness():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    assert synthesize(ctx(), reports, [])["debate_status"] == "complete_debate"
    for missing in ("bull_researcher", "bear_researcher", "red_team"):
        partial = dict(reports)
        partial.pop(missing)
        assert synthesize(ctx(), partial, [])["debate_status"] == "partial_debate", missing
    no_mtf = ctx()
    no_mtf["smc"] = {}
    assert synthesize(no_mtf, reports, [])["debate_status"] == "insufficient_context"


def test_parse_error_reports_position():
    from research_team import parse_agent_json

    payload, error = parse_agent_json('{"agent": "bull_researcher", "findings": [}')
    assert payload is None
    assert "line" in error and "column" in error and "char" in error, error
    assert parse_agent_json("")[1] == "empty answer"


def test_synthetic_macro_news_cannot_gate_execution():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["macro_analyst"]["payload"]["activation_conditions"] = [
        "Add applicable macro data to authorize the setup."]
    reports["news_analyst"]["payload"]["execution_blockers"] = [
        "Provide a timestamped news catalyst."]
    synthetic = synthesize(ctx(macro_na=True), reports, [])
    assert synthetic["activation_conditions"] == []
    assert synthetic["execution_blockers"] == []
    reasons = [reason
               for group in synthetic["other_conditions_grouped"]["not_applicable"]
               for reason in group["routing_reasons"]]
    assert any("synthetic" in reason for reason in reasons), reasons
    # On a non-synthetic instrument the same items stay execution conditions.
    fx = synthesize(ctx(macro_na=False), reports, [])
    assert fx["activation_conditions"] == ["Add applicable macro data to authorize the setup."]
    assert fx["execution_blockers"] == ["Provide a timestamped news catalyst."]


def test_structured_conditions_keep_logic_and_sequence():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["smc_analyst"]["payload"]["activation_conditions"] = [
        {"event": "M5 CHoCH aligned with H4", "scenario": "execution_timing",
         "logic": "all", "sequence": 2},
        {"event": "M5 CHoCH aligned with H4", "scenario": "execution_timing",
         "logic": "any", "sequence": 1}]
    group = synthesize(ctx(), reports, [])["activation_conditions_grouped"][0]
    assert set(group["logic"]) == {"all", "any"}
    assert group["sequence"] == 1


def test_condition_logic_and_sequence_are_validated():
    bad_logic = report("smc_analyst", activation_conditions=[{"event": "x", "logic": "xor"}])
    assert any("logic" in e for e in
               validate_report(bad_logic, "smc_analyst", ctx())["errors"])
    bad_sequence = report("smc_analyst", activation_conditions=[{"event": "x", "sequence": "first"}])
    assert any("sequence" in e for e in
               validate_report(bad_sequence, "smc_analyst", ctx())["errors"])


def test_journal_reference_to_failed_agent_is_flagged():
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["bear_researcher"] = {"payload": None,
                                  "validation": {"ok": False, "errors": ["empty answer"]}}
    reports["synthesizer"]["payload"]["evidence"] = [
        {"claim": "bear view", "source": "journal:bear_researcher",
         "timestamp": "2026-01-01T00:00:00Z"}]
    findings = deterministic_red_team(ctx(), reports)
    assert any(f["kind"] == "provenance_ambiguous" and f["agent"] == "synthesizer"
               for f in findings), findings


def test_trace_classifies_generation_failures():
    reports = {
        "a": {"payload": None, "validation": {"ok": False, "errors": ["x"]},
              "execution": {"finish_reason": "length"}},
        "b": {"payload": None, "validation": {"ok": False, "errors": ["empty answer"]},
              "execution": {"response_empty": True}},
        "c": {"payload": None, "validation": {"ok": False, "errors": ["x"]},
              "execution": {"completion_tokens": 4000, "visible_output_tokens": 0}},
        "d": {"payload": None, "validation": {"ok": False, "errors": ["x"]},
              "execution": {}},
        "e": {"payload": None, "validation": {"ok": False, "errors": ["HTTP 500"]},
              "execution": {"status": "llm_error", "error": "HTTP 500"}},
        "f": {"payload": report("bull_researcher"),
              "validation": {"ok": False, "errors": ["bad"]}},
        "g": {"payload": report("bear_researcher"), "validation": {"ok": True}},
    }
    trace = {row["agent_id"]: row for row in synthesize(ctx(), reports, [])["agent_trace"]}
    assert trace["a"]["generation_status"] == "truncated"
    assert trace["b"]["generation_status"] == "empty_response"
    assert trace["c"]["generation_status"] == "reasoning_only"
    assert trace["d"]["generation_status"] == "malformed_json"
    assert trace["e"]["generation_status"] == "provider_error"
    assert trace["f"]["generation_status"] == "validation_failed"
    assert trace["g"]["generation_status"] == "complete"


def test_trace_keeps_generation_metadata():
    execution = {"requested_max_output_tokens": 9999, "prompt_tokens": 100,
                 "completion_tokens": 50, "reasoning_tokens": 10,
                 "visible_output_tokens": 40, "finish_reason": "stop",
                 "request_id": "req-1"}
    reports = {"red_team": {"payload": report("red_team"), "validation": {"ok": True},
                            "execution": execution}}
    row = {r["agent_id"]: r for r in synthesize(ctx(), reports, [])["agent_trace"]}["red_team"]
    assert row["requested_max_output_tokens"] == 9999
    assert row["reasoning_tokens"] == 10
    assert row["visible_output_tokens"] == 40
    assert row["finish_reason"] == "stop"
    assert row["request_id"] == "req-1"


def test_unverified_smc_reference_is_advisory():
    context = ctx()
    context["zones"] = {"H1": [{"low": 88763.9, "high": 88800.0}]}
    reports = {agent: {"payload": report(agent), "validation": {"ok": True}} for agent in ROLES}
    reports["bear_researcher"]["payload"]["findings"] = [
        "H1 OB at 88763.9 is the demand zone",
        "M5 FVG at 99999.99 is the supply zone"]
    findings = deterministic_red_team(context, reports)
    flagged = [f for f in findings if f["kind"] == "unverified_reference"]
    assert [f["cited_value"] for f in flagged] == ["99999.99"], flagged
    assert flagged[0]["advisory"] is True
    # Advisory findings never turn into a hard blocker for the conclusion.
    result = synthesize(context, reports, findings)
    assert result["ai_conclusion"] == "WAIT"


def test_trace_carries_prior_report_provenance():
    execution = {"status": "success",
                 "prior_agents_received": ["bull_researcher", "bear_researcher"],
                 "prior_reports_count": 2, "replanning_status": "success"}
    reports = {"red_team": {"payload": report("red_team"), "validation": {"ok": True},
                            "execution": execution}}
    trace = {row["agent_id"]: row for row in synthesize(ctx(), reports, [])["agent_trace"]}
    assert trace["red_team"]["prior_agents_received"] == ["bull_researcher", "bear_researcher"]
    assert trace["red_team"]["prior_reports_count"] == 2
    assert trace["red_team"]["replanning_status"] == "success"
    assert "prior_agents_received" not in trace["smc_analyst"]


def test_trace_reports_meta_availability():
    reports = {"bull_researcher": {"payload": report("bull_researcher"),
                                   "validation": {"ok": True},
                                   "execution": {"status": "success", "provider": "p",
                                                 "model": "m", "retry_count": 0}}}
    trace = {row["agent_id"]: row for row in synthesize(ctx(), reports, [])["agent_trace"]}
    assert trace["bull_researcher"]["meta_available"] is True
    assert trace["bull_researcher"]["provider"] == "p"
    assert trace["smc_analyst"]["meta_available"] is False
    assert trace["smc_analyst"]["provider"] is None


def test_synthesizer_trace_marks_missing_agents_not_run():
    reports = {"bull_researcher": {"payload": report("bull_researcher"),
                                   "validation": {"ok": True}}}
    result = synthesize(ctx(), reports, [])
    trace = {row["agent_id"]: row for row in result["agent_trace"]}
    assert set(trace) == set(ROLES)
    assert trace["bull_researcher"]["status"] == "success"
    assert trace["synthesizer"]["status"] == "not_run"
    assert "synthesizer" in result["agents_not_run"]


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def test_full_run_reports_and_decision():
    calls = []

    def llm(agent, messages):
        calls.append(agent)
        return fake_llm(agent, messages)

    result = run_research(ctx(), llm)
    assert calls == list(ROLES)
    assert result["context_hash"] == "hash123"
    assert set(result["reports"]) == set(ROLES)
    assert result["budget"]["calls"] == 10
    assert result["decision"]["engine_verdict"] == "CAUTION"
    assert result["decision"]["ai_conclusion"] in ("WAIT", "NO_SETUP")
    json.dumps(result)


def test_call_budget_is_enforced():
    calls = []
    result = run_research(ctx(), lambda agent, messages: (calls.append(agent), fake_llm(agent, messages))[1],
                          ResearchConfig(max_llm_calls=3))
    assert len(calls) == 3
    assert result["budget"]["calls"] == 3
    assert any(t.get("skipped") == "call_budget" for t in result["transcript"])


def test_char_budget_is_enforced():
    result = run_research(ctx(), fake_llm, ResearchConfig(max_total_chars=10))
    assert result["budget"]["calls"] == 0
    assert any(t.get("skipped") == "char_budget" for t in result["transcript"])


def test_one_failing_agent_does_not_stop_the_team():
    def llm(agent, messages):
        if agent == "smc_analyst":
            raise RuntimeError("model timeout")
        return fake_llm(agent, messages)

    result = run_research(ctx(), llm)
    assert "RuntimeError" in result["reports"]["smc_analyst"]["error"]
    assert result["reports"]["smc_analyst"]["attempts"] == 2  # one retry
    assert result["reports"]["bull_researcher"]["payload"]["agent"] == "bull_researcher"
    assert result["budget"]["calls"] == 11


def test_cancellation_stops_before_the_next_call():
    calls = []
    ticks = {"n": 0}

    def cancel():
        ticks["n"] += 1
        return ticks["n"] > 1

    run_research(ctx(), lambda agent, messages: (calls.append(agent), fake_llm(agent, messages))[1],
                 cancel=cancel)
    assert len(calls) == 1


def test_plan_research_makes_no_call():
    plan = plan_research(ctx())
    assert len(plan["agents"]) == 10
    assert plan["agents"][0]["messages"][0]["role"] == "system"
    assert plan["context_hash"] == "hash123"


def test_team_config_has_no_secret():
    config = team_config({"smc_analyst": "openai/gpt-test"})
    text = json.dumps(config)
    assert len(config["members"]) == 10
    assert "api_key" not in text and "sk-" not in text
    assert config["members"][1]["model"] == "openai/gpt-test"


def test_llm_failure_is_retried_once():
    attempts = {"n": 0}

    def flaky(agent, messages):
        if agent == "smc_analyst" and attempts["n"] == 0:
            attempts["n"] += 1
            raise RuntimeError("model timeout")
        return fake_llm(agent, messages)

    result = run_research(ctx(), flaky, ResearchConfig(max_retries=1))
    entry = result["reports"]["smc_analyst"]
    assert entry["payload"]["agent"] == "smc_analyst"
    assert entry["attempts"] == 2
    assert result["budget"]["calls"] == 11


def test_exhausted_retry_keeps_the_error_and_the_other_reports():
    def always(agent, messages):
        if agent == "smc_analyst":
            raise RuntimeError("provider down")
        return fake_llm(agent, messages)

    result = run_research(ctx(), always, ResearchConfig(max_retries=1))
    assert "RuntimeError" in result["reports"]["smc_analyst"]["error"]
    assert result["reports"]["smc_analyst"]["attempts"] == 2
    assert result["reports"]["bull_researcher"]["payload"]["agent"] == "bull_researcher"
    assert result["budget"]["calls"] == 11


def test_cross_examination_flags_overconfidence_unaddressed_and_unattributed():
    reports = {
        "bull_researcher": {"payload": report("bull_researcher", findings=["H4 bullish setup"],
                                               confidence="high")},
        "bear_researcher": {"payload": report("bear_researcher", findings=[])},
        "red_team": {"payload": report("red_team", findings=["I disagree"])},
    }
    kinds = {f["kind"] for f in cross_examine(ctx(), reports)["findings"]}
    assert {"unaddressed", "overconfidence", "unsupported_claim"} <= kinds


def test_cross_examination_arbitrates_timeframe_disagreement():
    reports = {
        "bull_researcher": {"payload": report("bull_researcher", findings=["H4 bullish continuation"])},
        "bear_researcher": {"payload": report("bear_researcher", findings=["H4 bearish reversal"])},
    }
    findings = cross_examine(ctx(), reports)["findings"]
    assert any(f["kind"] == "contradiction" and "H4" in f["detail"] for f in findings)


if __name__ == "__main__":
    sys.exit(run(globals()))
