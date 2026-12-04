"""Candle / tick replay with future-bar masking.

Deterministic replay for SMC backtesting. The caller advances one step at a
time; `visible()` never returns a candle with index > cursor, which removes
look-ahead bias by construction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Sequence

from smc import Candle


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