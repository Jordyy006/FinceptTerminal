"""Market Context Engine (P3.2).

Builds the single normalized snapshot every research agent receives, so no two
agents can reason on different market states.

Everything is pure input/output: candles, journal entries, news and macro items
are passed in. The C++ side (PythonRunner/DataHub) or the CLI supplies them.

Contract highlights
    * `as_of` is UTC; every timeframe uses only candles CLOSED at that instant.
    * every information block keeps its `source` and `timestamp`.
    * the deterministic SMC verdict is included as-is and cannot be overridden
      by an agent.
    * for synthetic indices (Deriv), macro events are marked NOT_APPLICABLE and
      can never be used as explanatory factors.

    from market_context import build_market_context
    ctx = build_market_context("Volatility 75 Index", {"H4": [...], ...},
                               category="synthetic", as_of="2026-12-06T10:00:00Z")
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path

_CUSTOM_ROOT = Path(__file__).resolve().parents[1]
for _sub in ("trading_engines/smc", "trading_engines/journal", "trading_engines/risk"):
    _p = str(_CUSTOM_ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from mtf import HIERARCHY, align_timeframes, confluence  # noqa: E402
from performance import performance  # noqa: E402
from smc import analyze  # noqa: E402
from validator import validate_roles  # noqa: E402

ENGINE = "fincept-quant-intelligence/market-context"
ATR_PERIOD = 14

SYNTHETIC_HINTS = ("volatility", "boom", "crash", "step index", "jump ", "range break",
                   "drift switch", "gainx", "painx", "dex ")
INDEX_HINTS = ("us30", "us500", "nas100", "spx", "ger40", "uk100", "jp225", "hk50",
               "dax", "ftse", "cac", "nikkei", "index")
COMMODITY_HINTS = ("xau", "xag", "wti", "brent", "usoil", "ngas", "copper", "gold", "silver")
CRYPTO_HINTS = ("btc", "eth", "sol", "xrp", "doge", "bnb", "ada")
CURRENCIES = {"usd", "eur", "gbp", "jpy", "chf", "cad", "aud", "nzd", "mxn", "zar",
              "try", "sek", "nok", "pln", "hkd", "sgd", "cnh"}


def instrument_category(symbol: str) -> str:
    """Best-effort category of an instrument name (never a market prediction)."""
    s = (symbol or "").strip().lower()
    if any(hint in s for hint in SYNTHETIC_HINTS):
        return "synthetic"
    if any(hint in s for hint in CRYPTO_HINTS):
        return "crypto"
    if any(hint in s for hint in INDEX_HINTS):
        return "index"
    if any(hint in s for hint in COMMODITY_HINTS):
        return "commodity"
    if len(s) == 6 and (s[:3] in CURRENCIES or s[3:] in CURRENCIES):
        return "fx"
    return "fx"


def resolve_category(symbol: str, requested: str | None = None) -> dict:
    """'auto' -> inferred category; an explicit wrong choice is reported, not hidden."""
    inferred = instrument_category(symbol)
    requested = (requested or "auto").lower()
    resolved = inferred if requested == "auto" else requested
    return {"category": resolved, "requested": requested, "inferred": inferred,
            "mismatch": resolved != inferred}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _jsonable(value):
    if is_dataclass(value) and not isinstance(value, type):
        return {k: _jsonable(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def true_range(candles) -> list[float]:
    out = []
    for i, candle in enumerate(candles):
        if i == 0:
            out.append(candle.high - candle.low)
            continue
        prev = candles[i - 1].close
        out.append(max(candle.high - candle.low, abs(candle.high - prev), abs(candle.low - prev)))
    return out


def atr(candles, period: int = ATR_PERIOD) -> float | None:
    """Simple-average ATR (not Wilder): documented and deterministic."""
    if len(candles) < period + 1:
        return None
    ranges = true_range(candles)[-period:]
    return sum(ranges) / len(ranges)


def _normalize_items(items, default_source: str) -> list[dict]:
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        out.append({
            "title": item.get("title") or item.get("name") or "",
            "summary": item.get("summary") or item.get("description") or "",
            "source": item.get("source") or default_source,
            "timestamp": item.get("timestamp") or item.get("published") or item.get("date") or "",
            "url": item.get("url") or "",
        })
    return out


def _last_candle(candles) -> dict | None:
    if not candles:
        return None
    c = candles[-1]
    return {"timestamp": c.timestamp, "open": c.open, "high": c.high,
            "low": c.low, "close": c.close, "volume": c.volume, "is_closed": c.is_closed}


def _compact_tf(report: dict, candles) -> dict:
    return {
        "role": report.get("role", ""),
        "bias": report.get("bias", "neutral"),
        "session": report.get("session", "other"),
        "status": report.get("status", "CAUTION"),
        "last_event": report.get("last_event"),
        "structure": report.get("structure", []),
        "zones": {k: report.get("zones", {}).get(k) for k in
                  ("order_blocks", "fvgs", "active_order_blocks", "active_fvgs")},
        "zone_interaction": report.get("zone_interaction"),
        "events": report.get("events", {}),
        "premium_discount": report.get("premium_discount", {}),
        "last_candle": _last_candle(candles),
        "count": report.get("count", 0),
        "dropped_unclosed": report.get("dropped_unclosed", 0),
        "last_closed": report.get("last_closed"),
        "last_close_time": report.get("last_close_time"),
        "age_seconds": report.get("age_seconds"),
        "stale": report.get("stale", False),
    }


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------


def build_market_context(symbol: str, candles_by_tf: dict, category: str = "fx",
                         as_of=None, spec: dict | None = None,
                         journal_entries=None, news_items=None, macro_items=None,
                         start_equity: float | None = None, risk_pct: float = 1.0,
                         generated_at: str | None = None) -> dict:
    """One snapshot shared by every agent of a research run."""
    resolved = resolve_category(symbol, category)
    category = resolved["category"]
    mtf = confluence(candles_by_tf, as_of=as_of, category=category, spec=spec)
    as_of_iso = mtf["as_of"]

    aligned_by_tf = align_timeframes(candles_by_tf, as_of)["by_tf"]
    per_timeframe = {}
    volatility = {}
    for tf, report in mtf["timeframes"].items():
        # mtf already aligned and dropped unclosed bars; recover that slice.
        candles = aligned_by_tf.get(tf, [])
        per_timeframe[tf] = _compact_tf(report, candles)
        value = atr(candles)
        volatility[tf] = {"atr": value, "period": ATR_PERIOD,
                          "last_close": candles[-1].close if candles else None}

    # Validator roles need the per-timeframe snapshots.
    if spec:
        snaps = {tf: analyze(rows) for tf, rows in aligned_by_tf.items() if rows}
        roles = validate_roles(aligned_by_tf, snaps, spec)
    else:
        roles = {"status": "NOT_RUN", "reason": "no strategy spec provided", "roles": {}, "missing": []}

    zones = {"by_timeframe": {}, "active": []}
    events = {"structure": [], "liquidity": [], "displacement": []}
    for tf, report in mtf["timeframes"].items():
        zone_block = report.get("zones") or {}
        zones["by_timeframe"][tf] = {
            "order_blocks": zone_block.get("active_order_blocks", []),
            "fvgs": zone_block.get("active_fvgs", []),
        }
        for kind, key in (("order_block", "active_order_blocks"), ("fvg", "active_fvgs")):
            for zone in zone_block.get(key, []) or []:
                zones["active"].append(dict(zone, timeframe=tf, kind=kind))
        if report.get("last_event"):
            events["structure"].append(dict(report["last_event"], timeframe=tf))
        liq = report.get("events") or {}
        events["liquidity"].append({"timeframe": tf,
                                    "swept_high": liq.get("swept_high", False),
                                    "swept_low": liq.get("swept_low", False)})
        if liq.get("last_displacement"):
            events["displacement"].append(dict(liq["last_displacement"], timeframe=tf))

    history_stats = {"available": False, "reason": "no journal entries provided"}
    if journal_entries:
        history_stats = {"available": True, "source": "journal", **performance(
            journal_entries, start_equity=start_equity, risk_pct=risk_pct)}
        history_stats["entries"] = len(list(journal_entries))

    news = _normalize_items(news_items, "news")
    macro = _normalize_items(macro_items, "macro")
    synthetic = (category or "").lower() == "synthetic"
    macro_news = {
        "news": news,
        "macro": macro,
        "not_applicable": synthetic,
        "use_as_factor": not synthetic,
        "reason": ("synthetic index: macro events do not describe its price mechanism"
                   if synthetic else ""),
    }

    missing = list(mtf.get("missing", []))
    stale = [tf for tf, row in per_timeframe.items() if row.get("stale")]
    warnings = []
    if resolved["mismatch"]:
        warnings.append(
            f"instrument/category mismatch: {symbol} looks like {resolved['inferred']} "
            f"but {resolved['requested']} was requested")
    for tf, row in per_timeframe.items():
        if row.get("dropped_unclosed"):
            warnings.append(f"{tf}: {row['dropped_unclosed']} unclosed candle(s) excluded")
        if row.get("error"):
            warnings.append(f"{tf}: {row['error']}")
    data_quality = {
        "missing_timeframes": missing,
        "stale_timeframes": stale,
        "warnings": warnings,
        "complete": not missing,
        "sources": sorted({
            "mt5", "smc", "mtf",
            *(["journal"] if journal_entries else []),
            *(["news"] if news else []),
            *(["macro"] if macro else []),
        }),
    }

    context = {
        "engine": ENGINE,
        "as_of": as_of_iso,
        "instrument": {"symbol": symbol, "category": category,
                       "requested_category": resolved["requested"],
                       "inferred_category": resolved["inferred"],
                       "category_mismatch": resolved["mismatch"]},
        "smc": {
            "per_timeframe": per_timeframe,
            "mtf": {
                "verdict": mtf["verdict"],
                "bias": mtf["bias"],
                "alignment": mtf["alignment"],
                "confirm_timeframe": mtf["confirm_timeframe"],
                "context": mtf["context"],
                "intermediate": mtf["intermediate"],
                "setup": mtf["setup"],
                "execution": mtf["execution"],
                "divergences": mtf["divergences"],
                "missing": mtf.get("missing", []),
                "protected_level": mtf.get("protected_level"),
                "broke_protected": mtf.get("broke_protected"),
                "level_breach": (mtf.get("structure_events") or {}).get("level_breach"),
                "htf_invalidation": (mtf.get("structure_events") or {}).get("htf_invalidation"),
            },
            "validator": roles,
        },
        "zones": zones,
        "events": events,
        "volatility": {"by_timeframe": volatility, "method": f"ATR({ATR_PERIOD}) simple average on closed bars"},
        "history_stats": history_stats,
        "macro_news": macro_news,
        "data_quality": data_quality,
        "provenance": {
            "generated_at": generated_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "as_of": as_of_iso,
            "mt5_symbol": symbol,
            "inputs": {
                "timeframes": sorted(candles_by_tf.keys()),
                "journal_entries": len(list(journal_entries)) if journal_entries else 0,
                "news_items": len(news),
                "macro_items": len(macro),
                "strategy_spec": bool(spec),
            },
        },
    }
    context["context_hash"] = context_hash(context)
    return context


def context_hash(context: dict) -> str:
    """Stable hash of the decision content (generated_at excluded)."""
    payload = {k: v for k, v in context.items() if k not in ("context_hash", "provenance")}
    return hashlib.sha256(json.dumps(_jsonable(payload), sort_keys=True,
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def render_context_for_agent(context: dict, max_chars: int = 6000) -> str:
    """Compact, evidence-labelled text for an LLM prompt."""
    mtf = context.get("smc", {}).get("mtf", {})
    lines = [
        f"INSTRUMENT: {context['instrument']['symbol']} ({context['instrument']['category']})",
        f"AS OF (UTC): {context['as_of']}",
        f"SMC ENGINE VERDICT (immutable): {mtf.get('verdict')} "
        f"| context {mtf.get('context', {}).get('status')} "
        f"| setup {mtf.get('setup', {}).get('status')} "
        f"| execution {mtf.get('execution', {}).get('status')}",
        "",
        "PER TIMEFRAME (last closed candle):",
    ]
    for tf in HIERARCHY:
        row = context.get("smc", {}).get("per_timeframe", {}).get(tf)
        if not row:
            lines.append(f"  {tf}: MISSING")
            continue
        event = row.get("last_event") or {}
        event_text = (f"{event.get('kind')} {event.get('direction')} @ {event.get('level')}"
                      if event else "no structure event")
        lines.append(
            f"  {tf} [{row.get('role')}] bias={row.get('bias')} session={row.get('session')} "
            f"last_close={row.get('last_close_time')} age={row.get('age_seconds')}s "
            f"stale={row.get('stale')} zones=OB:{row.get('zones', {}).get('order_blocks')}"
            f"/FVG:{row.get('zones', {}).get('fvgs')} event={event_text}")
    lines += ["", "DIVERGENCES:"]
    divergences = mtf.get("divergences") or []
    lines += [f"  {d['timeframe']}: {d['kind']} - {d['reason']}" for d in divergences] or ["  none"]
    lines += ["", "DATA QUALITY:"]
    quality = context.get("data_quality", {})
    lines.append(f"  missing={quality.get('missing_timeframes')} stale={quality.get('stale_timeframes')}")
    lines += [f"  warning: {w}" for w in quality.get("warnings", [])]
    macro = context.get("macro_news", {})
    if macro.get("not_applicable"):
        lines += ["", f"MACRO/NEWS: NOT_APPLICABLE - {macro.get('reason')}"]
    text = "\n".join(lines)
    return text if len(text) <= max_chars else text[:max_chars] + "\n...[truncated]"
