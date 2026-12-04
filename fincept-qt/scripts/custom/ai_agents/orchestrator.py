"""TradingAgents-style multi-agent orchestration (local, no Fincept credits).

Each agent is a pure function over a shared market context dict. The red team
can force the final verdict to "insufficient_evidence" when a critical input
is missing — not merely because an agent had nothing new to add.
"""

from __future__ import annotations

from typing import Callable

Context = dict

# Inputs the final report cannot be produced without. A missing key (or an
# empty value) is enough for the red team to veto.
REQUIRED_CONTEXT = ("smc", "stats", "macro", "risk")


def market_context(ctx: Context) -> dict:
    return {"role": "market_context", "summary": ctx.get("summary", ""), "data": ctx}


def smc_analyst(ctx: Context) -> dict:
    return {"role": "smc_analyst", "bias": ctx.get("smc", {}).get("bias", "neutral")}


def quant_analyst(ctx: Context) -> dict:
    return {"role": "quant_analyst", "stats": ctx.get("stats", {})}


def macro_analyst(ctx: Context) -> dict:
    return {"role": "macro_analyst", "events": ctx.get("macro", [])}


def bull_analyst(ctx: Context) -> dict:
    return {"role": "bull_analyst", "args": ctx.get("bull_args", [])}


def bear_analyst(ctx: Context) -> dict:
    return {"role": "bear_analyst", "args": ctx.get("bear_args", [])}


def risk_analyst(ctx: Context) -> dict:
    return {"role": "risk_analyst", "risk": ctx.get("risk", {})}


def red_team(ctx: Context, reports: list[dict]) -> dict:
    """Finds missing critical inputs; can veto."""
    missing = [k for k in REQUIRED_CONTEXT if not ctx.get(k)]
    return {"role": "red_team", "veto": bool(missing), "missing": missing}


AGENTS: list[Callable] = [market_context, smc_analyst, quant_analyst, macro_analyst,
                          bull_analyst, bear_analyst, risk_analyst]


def run_team(ctx: Context) -> dict:
    reports = [fn(ctx) for fn in AGENTS]
    red = red_team(ctx, reports)
    reports.append(red)
    if red["veto"]:
        verdict = "insufficient_evidence"
    else:
        verdict = ctx.get("smc", {}).get("verdict", "REJECT")
    return {"verdict": verdict, "reports": reports, "red_team": red}
