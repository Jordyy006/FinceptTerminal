"""Multi-market SMC scanner.

Deterministic scoring over a symbol universe. Input is plain candle data
({symbol: {timeframe: [Candle]}}), so it runs offline in tests, from the MT5
scanner script, or from the bot - no hidden I/O.

Filters are explicit: a setup either matches every requested condition or it
does not. The verdict comes from `mtf.analyze_mtf`, which is a rule-based
confluence heuristic - the output always says so and never claims a
statistical probability.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields

from mtf import analyze_mtf
from smc import Candle, analyze
from zone_select import select_obs

DISCLAIMER = ("SMC confluence is a rule-based heuristic, not a validated "
              "statistical edge. Confirm with backtested data before risking capital. "
              "aucun avantage statistique démontré (validation PRE-FNCPT-001 : NO_EDGE).")


@dataclass
class ScanFilters:
    bias: str | None = None                  # "bullish" | "bearish" | "neutral"
    direction: str | None = None             # latest structure direction
    min_alignment: float = 0.0
    require_structure: list[str] = field(default_factory=list)  # ["BOS","CHOCH"]
    require_fvg: bool = False
    require_ob: bool = False
    require_sweep: bool = False
    require_displacement: bool = False
    sessions: list[str] = field(default_factory=list)
    recent_bars: int = 20
    min_score: float = 0.0
    max_results: int = 0
    ob_mode: str = "legacy"                 # "legacy" | "strict" (02B-1a lifecycle)

    def __post_init__(self):
        if self.ob_mode not in ("legacy", "strict"):
            raise ValueError(f"unknown ob_mode {self.ob_mode!r}")

    @classmethod
    def from_dict(cls, row: dict | None) -> "ScanFilters":
        if not row:
            return cls()
        allowed = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in row.items() if k in allowed})


def _recent(items, last_index: int, recent_bars: int, key: str) -> list:
    floor = last_index - max(1, recent_bars)
    return [it for it in items if int(_get(it, key, 0)) >= floor]


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def evaluate_symbol(symbol: str, candles_by_tf: dict, filters: ScanFilters) -> dict:
    """Evaluate one symbol. Always returns a dict (with `error` when unusable)."""
    usable = {tf: c for tf, c in (candles_by_tf or {}).items() if c}
    if not usable:
        return {"symbol": symbol, "qualified": False, "error": "no candles"}

    mtf = analyze_mtf(usable)
    confirm_tf = mtf.get("confirm_timeframe", "none")
    candles = usable.get(confirm_tf) or next(iter(usable.values()))
    snap = analyze(candles)
    last = len(candles) - 1

    structure = _recent(snap.get("structure", []), last, filters.recent_bars, "index")
    fvgs = _recent(snap.get("fvgs", []), last, filters.recent_bars, "created_index")
    obs = select_obs(snap, last, filters.ob_mode, filters.recent_bars)
    displacement = [i for i in snap.get("displacement", []) if i >= last - max(1, filters.recent_bars)]
    liquidity = snap.get("liquidity", {})
    sweep = bool(liquidity.get("swept_high") or liquidity.get("swept_low"))
    kinds = {_get(e, "kind") for e in structure}
    latest = structure[-1] if structure else None
    direction = _get(latest, "direction", "") if latest else ""
    session = snap.get("session", "other")

    failures = []
    if filters.require_structure and not any(k in kinds for k in filters.require_structure):
        failures.append("structure " + "/".join(filters.require_structure))
    if filters.require_fvg and not fvgs:
        failures.append("fvg")
    if filters.require_ob and not obs:
        failures.append("order block")
    if filters.require_sweep and not sweep:
        failures.append("liquidity sweep")
    if filters.require_displacement and not displacement:
        failures.append("displacement")
    if filters.bias and mtf.get("bias") != filters.bias:
        failures.append(f"bias {filters.bias}")
    if filters.direction and direction != filters.direction:
        failures.append(f"direction {filters.direction}")
    if mtf.get("alignment", 0.0) < filters.min_alignment:
        failures.append(f"alignment {filters.min_alignment}")
    if filters.sessions and session not in filters.sessions:
        failures.append(f"session {session}")

    score = (
        float(mtf.get("alignment", 0.0)) * 2.0
        + (2.0 if structure else 0.0)
        + (1.0 if fvgs else 0.0)
        + (1.0 if obs else 0.0)
        + (1.0 if sweep else 0.0)
        + (1.0 if displacement else 0.0)
    )
    if score < filters.min_score:
        failures.append(f"score {filters.min_score}")

    events = [f"{_get(e, 'kind')} {_get(e, 'direction')}" for e in structure]
    if fvgs:
        events.append(f"{len(fvgs)} FVG")
    if obs:
        events.append(f"{len(obs)} OB")
    if sweep:
        events.append("sweep high" if liquidity.get("swept_high") else "sweep low")
    if displacement:
        events.append(f"{len(displacement)} displacement")

    return {
        "symbol": symbol,
        "timeframe": confirm_tf,
        "bias": mtf.get("bias", "neutral"),
        "confirm_bias": mtf.get("confirm_bias", "neutral"),
        "verdict": mtf.get("verdict", "REJECT"),
        "alignment": float(mtf.get("alignment", 0.0)),
        "session": session,
        "direction": direction,
        "score": score,
        "price": candles[-1].close if candles else 0.0,
        "events": events,
        "stages_failed": failures,
        "qualified": not failures,
    }


def scan(data: dict, filters: ScanFilters | None = None) -> dict:
    """Scan {symbol: {timeframe: [Candle]}} and return ranked matches."""
    filters = filters or ScanFilters()
    results = []
    errors = {}
    for symbol in sorted(data):
        result = evaluate_symbol(symbol, data[symbol], filters)
        if result.get("error"):
            errors[symbol] = result["error"]
            continue
        results.append(result)

    matches = [r for r in results if r["qualified"]]
    matches.sort(key=lambda r: (-r["score"], r["symbol"]))
    if filters.max_results:
        matches = matches[: filters.max_results]

    return {
        "scanned": len(results),
        "matched": len(matches),
        "matches": matches,
        "results": results,
        "errors": errors,
        "filters": {f.name: getattr(filters, f.name) for f in fields(filters)},
        "disclaimer": DISCLAIMER,
    }


def notification_text(matches: list[dict], max_lines: int = 8) -> dict:
    """ntfy title/message for a list of matches."""
    if not matches:
        return {"title": "SMC scan", "message": "No setup matched."}
    lines = [
        f"- {m['symbol']} {m['timeframe']} {m['bias']} {m['verdict']} score {m['score']:.1f}"
        for m in matches[:max_lines]
    ]
    extra = len(matches) - len(lines)
    if extra > 0:
        lines.append(f"... and {extra} more")
    lines.append(DISCLAIMER)
    return {"title": f"SMC scan: {len(matches)} setup(s)", "message": "\n".join(lines)}
