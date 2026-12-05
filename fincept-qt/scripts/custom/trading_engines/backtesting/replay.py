"""Candle / tick replay with future-bar masking.

Deterministic replay for SMC backtesting. The caller advances one step at a
time; `visible()` never returns a candle with index > cursor, which removes
look-ahead bias by construction.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from typing import Iterator, Sequence

from smc import Candle, analyze


@dataclass
class ReplayState:
    cursor: int
    total: int
    done: bool


class Replayer:
    def __init__(self, candles: Sequence[Candle], start: int = 0):
        self._candles = list(candles)
        self._cursor = max(0, start)

    @property
    def state(self) -> ReplayState:
        return ReplayState(self._cursor, len(self._candles), self._cursor >= len(self._candles))

    def visible(self) -> list[Candle]:
        """All candles up to and including the cursor (no future data)."""
        return self._candles[: self._cursor + 1]

    def step(self, n: int = 1) -> list[Candle]:
        self._cursor = min(len(self._candles), self._cursor + max(1, n))
        return self.visible()

    def rewind(self, n: int = 1) -> list[Candle]:
        self._cursor = max(0, self._cursor - max(1, n))
        return self.visible()

    def __iter__(self) -> Iterator[list[Candle]]:
        while not self.state.done:
            yield self.step()


def replay(candles: Sequence[Candle], start: int = 0) -> Iterator[list[Candle]]:
    return iter(Replayer(candles, start))


# ---------------------------------------------------------------------------
# Interactive session: play/pause, speed, seek, simulated entries/exits.
#
# The future never reaches the engine: every price used for a simulated fill
# comes from `visible()`, and `snapshot(analyze=True)` runs SMC on the visible
# candles only. Seeking backward rebuilds the state from the recorded actions,
# so it is deterministic and never resurrects a trade opened in the future.
# ---------------------------------------------------------------------------


@dataclass
class ReplayAction:
    at: int                 # cursor value at which the action is applied
    kind: str               # "open" | "close"
    side: str = ""          # "buy" | "sell" for open
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    exit: float | None = None
    reason: str = ""


@dataclass
class ReplayTrade:
    side: str
    entry: float
    stop: float
    target: float | None
    size: float
    opened_at: int
    closed_at: int | None = None
    exit: float | None = None
    r_multiple: float | None = None
    reason: str = ""


def candle_from_dict(row: dict) -> Candle:
    """Rebuild a Candle from JSON, ignoring unknown keys."""
    allowed = {"symbol", "timeframe", "timestamp", "open", "high", "low",
               "close", "volume", "source", "is_closed", "quality"}
    return Candle(**{k: v for k, v in row.items() if k in allowed})


def jsonable(value):
    """Recursively convert SMC dataclasses and tuples into JSON-safe values."""
    if is_dataclass(value) and not isinstance(value, type):
        return {k: jsonable(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


class ReplaySession:
    def __init__(self, candles: Sequence[Candle], start: int = 0, balance: float = 10000.0,
                 risk_pct: float = 1.0, speed: float = 1.0):
        self._candles = list(candles)
        self._balance = float(balance)
        self._risk_pct = float(risk_pct)
        self._speed = float(speed)
        self._playing = False
        self._actions: list[ReplayAction] = []
        self._cursor = 0
        self._trades: list[ReplayTrade] = []
        self._position: ReplayTrade | None = None
        self._seek(max(0, start))

    # ---- playback state -------------------------------------------------
    @property
    def speed(self) -> float:
        return self._speed

    @property
    def playing(self) -> bool:
        return self._playing

    def play(self) -> None:
        self._playing = True

    def pause(self) -> None:
        self._playing = False

    def toggle(self) -> bool:
        self._playing = not self._playing
        return self._playing

    def set_speed(self, speed: float) -> float:
        self._speed = max(0.1, float(speed))
        return self._speed

    # ---- navigation -----------------------------------------------------
    def visible(self) -> list[Candle]:
        if not self._candles:
            return []
        return self._candles[: self._cursor + 1]

    def step(self, n: int = 1) -> None:
        self._seek(self._cursor + max(1, n))

    def seek(self, index: int) -> None:
        self._seek(index)

    def _seek(self, target: int) -> None:
        if not self._candles:
            self._cursor = 0
            return
        target = max(0, min(len(self._candles) - 1, int(target)))
        # Deterministic rebuild from the action log.
        self._cursor = 0
        self._trades = []
        self._position = None
        for i in range(target + 1):
            self._cursor = i
            for action in [a for a in self._actions if a.at == i]:
                self._apply(action)

    def _apply(self, action: ReplayAction) -> None:
        if action.kind == "open":
            self._open(action)
        elif action.kind == "close":
            self._close(action)

    # ---- simulated trading ---------------------------------------------
    def open_trade(self, side: str, stop: float, entry: float | None = None,
                   target: float | None = None) -> ReplayTrade:
        if self._position is not None:
            raise ValueError("a position is already open")
        visible = self.visible()
        if not visible:
            raise ValueError("no candle to price the entry")
        action = ReplayAction(at=self._cursor, kind="open", side=side.lower(), stop=float(stop),
                              entry=float(entry) if entry is not None else visible[-1].close,
                              target=float(target) if target is not None else None)
        self._actions.append(action)
        self._open(action)
        return self._position

    def close_trade(self, exit_price: float | None = None, reason: str = "manual") -> ReplayTrade | None:
        if self._position is None:
            return None
        visible = self.visible()
        action = ReplayAction(at=self._cursor, kind="close", reason=reason,
                              exit=float(exit_price) if exit_price is not None else visible[-1].close)
        self._actions.append(action)
        self._close(action)
        return self._trades[-1] if self._trades else None

    def _open(self, action: ReplayAction) -> None:
        risk_per_unit = abs(action.entry - action.stop)
        if risk_per_unit <= 0 or action.entry is None or action.stop is None:
            return
        risk_amount = self._balance * self._risk_pct / 100.0
        self._position = ReplayTrade(
            side=action.side or "buy",
            entry=action.entry,
            stop=action.stop,
            target=action.target,
            size=risk_amount / risk_per_unit,
            opened_at=action.at,
        )

    def _close(self, action: ReplayAction) -> None:
        pos = self._position
        if pos is None:
            return
        exit_price = action.exit if action.exit is not None else pos.entry
        risk = abs(pos.entry - pos.stop)
        move = (exit_price - pos.entry) if pos.side == "buy" else (pos.entry - exit_price)
        pos.exit = exit_price
        pos.closed_at = action.at
        pos.r_multiple = move / risk if risk else 0.0
        pos.reason = action.reason
        self._trades.append(pos)
        self._position = None

    # ---- reporting ------------------------------------------------------
    def unrealized_r(self) -> float:
        pos = self._position
        if pos is None or not self._candles:
            return 0.0
        price = self.visible()[-1].close
        risk = abs(pos.entry - pos.stop)
        move = (price - pos.entry) if pos.side == "buy" else (pos.entry - price)
        return move / risk if risk else 0.0

    def realized_r(self) -> float:
        return sum(t.r_multiple or 0.0 for t in self._trades)

    def equity(self) -> float:
        risk_amount = self._balance * self._risk_pct / 100.0
        return self._balance + (self.realized_r() + self.unrealized_r()) * risk_amount

    def equity_curve(self) -> list[float]:
        risk_amount = self._balance * self._risk_pct / 100.0
        curve = [self._balance]
        total = 0.0
        for trade in self._trades:
            total += trade.r_multiple or 0.0
            curve.append(self._balance + total * risk_amount)
        curve.append(self.equity())
        return curve

    def max_drawdown_pct(self) -> float:
        peak = float("-inf")
        worst = 0.0
        for value in self.equity_curve():
            peak = max(peak, value)
            if peak > 0:
                worst = max(worst, (peak - value) / peak * 100.0)
        return worst

    def snapshot(self, with_analysis: bool = False) -> dict:
        visible = self.visible()
        total = len(self._candles)
        snap = {
            "cursor": self._cursor,
            "total": total,
            "done": self._cursor >= total - 1,
            "playing": self._playing,
            "speed": self._speed,
            "candles": [asdict(c) for c in visible],
            "trades": [asdict(t) for t in self._trades],
            "position": asdict(self._position) if self._position else None,
            "realized_r": self.realized_r(),
            "unrealized_r": self.unrealized_r(),
            "equity": self.equity(),
            "equity_curve": self.equity_curve(),
            "max_drawdown_pct": self.max_drawdown_pct(),
            "actions": [asdict(a) for a in self._actions if a.at <= self._cursor],
        }
        if with_analysis and visible:
            snap["analysis"] = jsonable(analyze(visible))
        return snap


def session_from_payload(payload: dict) -> ReplaySession:
    """Build a session from JSON: {candles, start, balance, risk_pct, speed, actions}."""
    candles = [candle_from_dict(row) for row in payload.get("candles", [])]
    session = ReplaySession(
        candles,
        start=int(payload.get("start", 0)),
        balance=float(payload.get("balance", 10000.0)),
        risk_pct=float(payload.get("risk_pct", 1.0)),
        speed=float(payload.get("speed", 1.0)),
    )
    for row in payload.get("actions", []) or []:
        session._actions.append(ReplayAction(**{k: row[k] for k in row if k in ReplayAction.__dataclass_fields__}))
    session._seek(int(payload.get("cursor", session._cursor)))
    return session