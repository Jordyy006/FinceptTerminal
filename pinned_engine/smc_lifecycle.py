"""SMC-02B-1a : cycle de vie des zones, additif.

Ne modifie ni Zone, ni order_blocks, ni market_structure.
Les entrées sont typées structurellement : candles[i] possède open/high/low/close,
structure[k] possède kind/direction/index.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class UniqueOrderBlock:
    direction: str
    origin_index: int          # identité : bougie d'origine
    low: float
    high: float
    known_at: int              # index de l'événement déclencheur le plus ancien
    trigger_indices: Tuple[int, ...]


@dataclass(frozen=True)
class ZoneLifecycle:
    block: UniqueOrderBlock
    state: str                 # "active" | "touched" | "invalidated"
    transitions: Tuple[Tuple[int, str], ...]


def unique_order_blocks(candles: Sequence, structure: Sequence) -> List[UniqueOrderBlock]:
    """Même règle d'origine que order_blocks(), dédupliquée par (direction, origine)."""
    found: dict = {}
    for ev in structure:
        if ev.kind not in ("BOS", "CHOCH"):
            continue
        origin: Optional[int] = None
        for j in range(ev.index - 1, -1, -1):
            c = candles[j]
            if ev.direction == "bullish" and c.close < c.open:
                origin = j
                break
            if ev.direction == "bearish" and c.close > c.open:
                origin = j
                break
        if origin is None:
            continue
        key = (ev.direction, origin)
        if key in found:
            prev = found[key]
            found[key] = UniqueOrderBlock(
                prev.direction, prev.origin_index, prev.low, prev.high,
                min(prev.known_at, ev.index),
                prev.trigger_indices + (ev.index,),
            )
        else:
            c = candles[origin]
            found[key] = UniqueOrderBlock(
                ev.direction, origin, c.low, c.high, ev.index, (ev.index,),
            )
    return sorted(found.values(), key=lambda b: (b.origin_index, b.direction))


def visible_at(block: UniqueOrderBlock, asof: int) -> bool:
    """La zone n'existe pour un consommateur qu'à partir de sa connaissance."""
    return block.known_at <= asof


def zone_lifecycle(candles: Sequence, block: UniqueOrderBlock,
                   asof: Optional[int] = None) -> ZoneLifecycle:
    """État de la zone en utilisant uniquement les clôtures jusqu'à `asof` inclus.

    Règles (contrat v2) :
    - touché : une bougie postérieure dont la plage recouvre [low, high] ;
    - invalidé : clôture strictement au-delà du bord opposé
      (bullish : close < low ; bearish : close > high) ;
    - une bougie qui touche puis clôt au-delà produit touched puis invalidated.
    """
    last = len(candles) - 1 if asof is None else min(asof, len(candles) - 1)
    state = "active"
    transitions: List[Tuple[int, str]] = []
    for i in range(block.known_at + 1, last + 1):
        c = candles[i]
        overlaps = c.low <= block.high and c.high >= block.low
        if block.direction == "bullish":
            beyond = c.close < block.low
        else:
            beyond = c.close > block.high
        if overlaps and state == "active":
            state = "touched"
            transitions.append((i, "touched"))
        if beyond:
            state = "invalidated"
            transitions.append((i, "invalidated"))
            break
    return ZoneLifecycle(block, state, tuple(transitions))
