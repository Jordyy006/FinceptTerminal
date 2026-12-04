"""Trading journal record + R-multiple statistics.

The journal stores executed trades AND unexecuted setups, so the knowledge base
can answer why a setup family underperforms in a given session.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Iterable


@dataclass
class JournalEntry:
    symbol: str
    timeframe: str
    timestamp: str
    session: str
    setup: str
    bias: str
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    risk: float | None = None
    r_multiple: float | None = None
    executed: bool = False
    exit_reason: str = ""
    followed_plan: bool = True
    notes: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def r_multiple(entry: float, stop: float, exit_price: float, side: str) -> float:
    risk = abs(entry - stop)
    if risk == 0:
        return 0.0
    move = (exit_price - entry) if side.lower() == "buy" else (entry - exit_price)
    return move / risk


def stats(entries: Iterable[JournalEntry]) -> dict:
    rows = [e for e in entries if e.executed and e.r_multiple is not None]
    if not rows:
        return {"trades": 0}
    wins = [e for e in rows if e.r_multiple > 0]
    losses = [e for e in rows if e.r_multiple <= 0]
    total_r = sum(e.r_multiple for e in rows)
    by_setup: dict[str, list[float]] = {}
    by_session: dict[str, list[float]] = {}
    for e in rows:
        by_setup.setdefault(e.setup, []).append(e.r_multiple)
        by_session.setdefault(e.session, []).append(e.r_multiple)
    return {
        "trades": len(rows),
        "win_rate": len(wins) / len(rows),
        "total_r": total_r,
        "avg_r": total_r / len(rows),
        "expectancy_r": total_r / len(rows),
        "by_setup": {k: sum(v) / len(v) for k, v in by_setup.items()},
        "by_session": {k: sum(v) / len(v) for k, v in by_session.items()},
        "followed_plan_pct": sum(e.followed_plan for e in rows) / len(rows),
    }