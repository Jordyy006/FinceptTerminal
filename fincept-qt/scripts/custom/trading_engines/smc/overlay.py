"""Chart-ready SMC overlay primitives.

Turns the snapshot from `smc.analyze()` into drawing instructions a chart can
consume directly:

    {"layers": [
       {"id": "structure", "label": ..., "visible": true, "count": 2,
        "items": [{"type": "level", "kind": "BOS", "direction": "bullish",
                   "index": 42, "price": 1.0834, "confirmed_index": 42, ...}]},
       ...
    ]}

Every item carries `confirmed_index`: the candle index at which the evidence
existed. A detector may never reference an index it could not have seen, so a
replay that feeds `candles[:cursor + 1]` can never draw something based on a
future bar. This is what makes the overlay safe to reuse inside the replay.

No I/O, no network - pure functions over normalized candles.
"""

from __future__ import annotations

from typing import Iterable, Sequence

from smc import Candle, analyze

LAYER_ORDER = (
    "structure",
    "order_blocks",
    "fvg",
    "liquidity",
    "premium_discount",
    "displacement",
)

LAYER_LABELS = {
    "structure": "BOS / CHoCH",
    "order_blocks": "Order Blocks",
    "fvg": "Fair Value Gaps",
    "liquidity": "Liquidity",
    "premium_discount": "Premium / Discount",
    "displacement": "Displacement",
}


def _get(obj, key, default=None):
    """Field of a dataclass or of a dict (JSON snapshots)."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _layer(layer_id: str, items: list[dict]) -> dict:
    return {
        "id": layer_id,
        "label": LAYER_LABELS[layer_id],
        "visible": True,
        "count": len(items),
        "items": items,
    }


def _structure_items(structure: Sequence) -> list[dict]:
    items = []
    for ev in structure:
        index = int(_get(ev, "index", 0))
        level = float(_get(ev, "level", 0.0))
        kind = _get(ev, "kind", "BOS")
        direction = _get(ev, "direction", "bullish")
        items.append({
            "type": "level",
            "kind": kind,
            "direction": direction,
            "index": index,
            "price": level,
            # A break is known on the candle that closes beyond the swing.
            "confirmed_index": index,
            "label": f"{kind} {level:.5f}",
        })
    return items


def _zone_items(zones: Sequence, structure: Sequence, kind_label: str) -> list[dict]:
    items = []
    for zone in zones:
        created = int(_get(zone, "created_index", 0))
        direction = _get(zone, "direction", "bullish")
        # An order block is only actionable once the break that produced it
        # happened; an FVG once the third candle closed. Both are reconstructed
        # here without changing the engine's dataclasses.
        if kind_label == "fvg":
            confirmed = created + 1
        else:
            confirmed = created + 1
            for ev in structure:
                ev_index = int(_get(ev, "index", 0))
                if ev_index > created and _get(ev, "direction") == direction:
                    confirmed = ev_index
                    break
        items.append({
            "type": "zone",
            "kind": kind_label,
            "direction": direction,
            "start_index": created,
            "end_index": None,  # extends to the right edge of the visible chart
            "low": float(_get(zone, "low", 0.0)),
            "high": float(_get(zone, "high", 0.0)),
            "mitigated": bool(_get(zone, "mitigated", False)),
            "invalidated": bool(_get(zone, "invalidated", False)),
            "confirmed_index": confirmed,
            "label": f"{kind_label.upper()} {direction}",
        })
    return items


def _liquidity_items(liq: dict, confirm_lag: int) -> list[dict]:
    items = []
    for key, kind, swept_key in (
        ("equal_highs", "equal_high", "swept_high"),
        ("equal_lows", "equal_low", "swept_low"),
    ):
        for swing in liq.get(key, []) or []:
            index = int(_get(swing, "index", 0))
            items.append({
                "type": "level",
                "kind": kind,
                "direction": "bearish" if kind == "equal_high" else "bullish",
                "index": index,
                "price": float(_get(swing, "price", 0.0)),
                # A fractal swing needs `right` candles to confirm.
                "confirmed_index": index + confirm_lag,
                "swept": bool(liq.get(swept_key, False)),
                "label": f"{kind.replace('_', ' ')}",
            })
    return items


def _premium_discount_items(pd: dict, last_index: int) -> list[dict]:
    if not pd or last_index < 0:
        return []
    equilibrium = float(pd.get("equilibrium", 0.0) or 0.0)
    premium = pd.get("premium")
    discount = pd.get("discount")
    items = [{
        "type": "range",
        "kind": "range",
        "low": float(discount[0]) if discount else equilibrium,
        "high": float(premium[1]) if premium else equilibrium,
        "equilibrium": equilibrium,
        "from_index": 0,
        "to_index": last_index,
        # The range depends on every visible candle, so it is only known at the
        # right edge of what is currently shown.
        "confirmed_index": last_index,
        "label": "PD range",
    }]
    if premium:
        items.append({
            "type": "range", "kind": "premium",
            "low": float(premium[0]), "high": float(premium[1]),
            "equilibrium": equilibrium, "from_index": 0, "to_index": last_index,
            "confirmed_index": last_index, "label": "Premium",
        })
    if discount:
        items.append({
            "type": "range", "kind": "discount",
            "low": float(discount[0]), "high": float(discount[1]),
            "equilibrium": equilibrium, "from_index": 0, "to_index": last_index,
            "confirmed_index": last_index, "label": "Discount",
        })
    return items


def _displacement_items(candles: Sequence[Candle], indexes: Iterable[int]) -> list[dict]:
    items = []
    for index in indexes:
        index = int(index)
        if index < 0 or index >= len(candles):
            continue
        candle = candles[index]
        items.append({
            "type": "marker",
            "kind": "displacement",
            "direction": "bullish" if candle.close >= candle.open else "bearish",
            "index": index,
            "price": candle.close,
            "confirmed_index": index,
            "label": "displacement",
        })
    return items


def build_overlay(
    candles: Sequence[Candle],
    analysis: dict | None = None,
    layers: Iterable[str] | None = None,
    confirm_lag: int = 2,
) -> dict:
    """Drawing primitives for one timeframe.

    `layers` restricts the output to the given ids (the UI's checkboxes).
    `confirm_lag` is the fractal `right` window used by the SMC engine.
    """
    last_index = len(candles) - 1
    if analysis is None:
        analysis = analyze(candles) if candles else {}

    wanted = set(layers) if layers is not None else set(LAYER_ORDER)
    structure = [e for e in (analysis.get("structure") or [])
                 if int(_get(e, "index", 0)) <= last_index]

    built: dict[str, list[dict]] = {
        "structure": _structure_items(structure),
        "order_blocks": _zone_items(analysis.get("order_blocks") or [], structure, "order_block"),
        "fvg": _zone_items(analysis.get("fvgs") or [], structure, "fvg"),
        "liquidity": _liquidity_items(analysis.get("liquidity") or {}, confirm_lag),
        "premium_discount": _premium_discount_items(analysis.get("premium_discount") or {}, last_index),
        "displacement": _displacement_items(candles, analysis.get("displacement") or []),
    }

    out = []
    for layer_id in LAYER_ORDER:
        if layer_id not in wanted:
            continue
        items = [it for it in built[layer_id] if int(it.get("confirmed_index", 0)) <= last_index]
        out.append(_layer(layer_id, items))

    return {
        "layers": out,
        "summary": {layer["id"]: layer["count"] for layer in out},
        "last_index": last_index,
        "session": analysis.get("session", "other"),
    }


def provisional_overlay(closed_candles: Sequence[Candle], forming_candle: Candle | None,
                        confirm_lag: int = 2) -> list[dict]:
    """Detections that only exist because of the forming candle.

    The engine runs on closed + forming, then keeps items whose
    `confirmed_index` is the forming bar's index. They are explicitly flagged
    `provisional` and must never reach the validator as confirmed evidence.
    Premium/discount is excluded: it is always a right-edge measurement.
    """
    if not closed_candles or forming_candle is None:
        return []
    extended = list(closed_candles) + [forming_candle]
    boundary = len(closed_candles)
    out: list[dict] = []
    for layer in build_overlay(extended, confirm_lag=confirm_lag)["layers"]:
        if layer["id"] == "premium_discount":
            continue
        for item in layer["items"]:
            if int(item.get("confirmed_index", 0)) >= boundary:
                flagged = dict(item)
                flagged["provisional"] = True
                flagged["layer"] = layer["id"]
                out.append(flagged)
    return out
