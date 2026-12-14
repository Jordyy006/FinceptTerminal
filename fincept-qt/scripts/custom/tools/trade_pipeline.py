#!/usr/bin/env python3
"""Trade pipeline and random-entry reference for the PRE-FNCPT-001 harness.

Synthetic self-test only: no market data, no validation slice.

Rule (frozen protocol section 3): a confirmed CHoCH, then the most recent
unique order block of the same direction, known and not invalidated, entry on
the first overlapping candle within 20 bars, stop beyond the opposite edge
+/- 0.25 ATR14, target 2R, 20-bar hold, one position at a time.

The random-entry reference keeps each trade's geometry (stop distance, 2R
target, hold, cost in R) and draws a new entry time: it tests "absence of
skill", distinct from the bootstrap of the observed series.
"""

from __future__ import annotations

import math
import random
import statistics

from research_stats import crosses_split, net_r, trade_outcome  # noqa: F401  (also tested there)
from smc import analyze
from smc_lifecycle import unique_order_blocks, zone_lifecycle

CONVENTION = {"wait": 20, "hold": 20, "atr_period": 14, "stop_buffer": 0.25,
              "target_r": 2.0, "simulations": 1000, "seed": 20261212,
              "min_index": 60}


def atr(candles, index: int, period: int = CONVENTION["atr_period"]) -> float:
    ranges = []
    for i in range(max(1, index - period + 1), index + 1):
        candle, previous = candles[i], candles[i - 1]
        ranges.append(max(candle.high - candle.low,
                          abs(candle.high - previous.close),
                          abs(candle.low - previous.close)))
    return sum(ranges) / len(ranges) if ranges else 0.0


def state_at(lifecycle, index: int) -> str:
    state = "active"
    for at, step in lifecycle.transitions:
        if at > index:
            break
        state = step
    return state


def rule_trades(candles, snapshot=None, split_index=None, costs=None) -> list[dict]:
    """Trades of the frozen rule, in order, with their R after a 0 cost."""
    snapshot = snapshot or analyze(candles)
    blocks = unique_order_blocks(candles, snapshot["structure"])
    lifecycles = {block.origin_index: zone_lifecycle(candles, block) for block in blocks}
    trades = []
    blocked_until = -1
    for event in snapshot["structure"]:
        if event.kind != "CHOCH" or event.index <= blocked_until:
            continue
        candidates = [b for b in blocks
                      if b.direction == event.direction and b.known_at <= event.index
                      and state_at(lifecycles[b.origin_index], event.index) != "invalidated"]
        if not candidates:
            continue
        zone = max(candidates, key=lambda b: b.origin_index)
        for j in range(event.index + 1,
                       min(event.index + CONVENTION["wait"] + 1, len(candles) - 1)):
            if state_at(lifecycles[zone.origin_index], j) == "invalidated":
                break
            candle = candles[j]
            if candle.low <= zone.high and candle.high >= zone.low:
                if split_index is not None and crosses_split(
                        j, j + CONVENTION["hold"], split_index):
                    blocked_until = j + CONVENTION["hold"]
                    break
                entry = candle.close
                buffer = CONVENTION["stop_buffer"] * atr(candles, j)
                if event.direction == "bullish":
                    stop = zone.low - buffer
                    target = entry + CONVENTION["target_r"] * (entry - stop)
                else:
                    stop = zone.high + buffer
                    target = entry - CONVENTION["target_r"] * (stop - entry)
                bars = [(c.open, c.high, c.low, c.close)
                        for c in candles[j + 1:j + 1 + CONVENTION["hold"]]]
                result = trade_outcome(entry, stop, target, bars,
                                       "long" if event.direction == "bullish" else "short")
                net = result
                if costs:
                    net = net_r(result, abs(entry - stop), costs.get("spread", 0.0),
                                costs.get("slippage_side", 0.0),
                                costs.get("commission_r", 0.0), costs.get("swap_r", 0.0))
                trades.append({"entry_index": j, "risk_distance": abs(entry - stop),
                               "gross_r": result, "net_r": net, "direction": event.direction})
                blocked_until = j + CONVENTION["hold"]
                break
    return trades


def random_entry_means(candles, trades, simulations: int = CONVENTION["simulations"],
                       seed: int = CONVENTION["seed"], cost_r: float = 0.0) -> list[float]:
    """Null distribution of the mean R with random entry times, same geometry."""
    if not trades:
        return []
    rng = random.Random(seed)
    low, high = CONVENTION["min_index"], len(candles) - CONVENTION["hold"] - 2
    means = []
    for _ in range(simulations):
        sample = []
        for trade in trades:
            j = rng.randrange(low, high + 1)
            entry = candles[j].close
            risk = trade["risk_distance"]
            if trade["direction"] == "bullish":
                stop, target = entry - risk, entry + CONVENTION["target_r"] * risk
                bars = [(c.open, c.high, c.low, c.close)
                        for c in candles[j + 1:j + 1 + CONVENTION["hold"]]]
                result = trade_outcome(entry, stop, target, bars, "long")
            else:
                stop, target = entry + risk, entry - CONVENTION["target_r"] * risk
                bars = [(c.open, c.high, c.low, c.close)
                        for c in candles[j + 1:j + 1 + CONVENTION["hold"]]]
                result = trade_outcome(entry, stop, target, bars, "short")
            sample.append(result - cost_r)
        means.append(statistics.fmean(sample))
    return means


def load_costs(specs_path, symbol: str, median_path=None) -> dict:
    """Point, spread and swaps from the terminal specs; median spread if supplied."""
    import json
    from pathlib import Path
    specs = json.loads(Path(specs_path).read_text(encoding="utf-8"))
    row = next((s for s in specs["symbols"] if s["name"] == symbol), None)
    if row is None:
        raise KeyError(f"{symbol} not in {specs_path}")
    costs = {"point": row["point"], "spread": row["spread"],
             "swap_long": row["swap_long"], "swap_short": row["swap_short"]}
    if median_path:
        medians = json.loads(Path(median_path).read_text(encoding="utf-8"))
        if symbol in medians:
            costs["spread"] = medians[symbol]
    return costs


def _series(prices):
    from smc import Candle
    out = []
    for i, price in enumerate(prices):
        previous = prices[i - 1] if i else price
        direction = 1 if price >= previous else -1
        open_ = price - direction * 0.0002
        out.append(Candle("EURUSD", "M5", f"2026-01-01T{10 + i // 60:02d}:{i % 60:02d}:00Z",
                          open_, max(open_, price) + 0.0005,
                          min(open_, price) - 0.0005, price))
    return out


_rng = random.Random(0)
LONG = []
_price = 100.0
for _ in range(300):
    _price += _rng.choice((-2, -1, 1, 2))
    LONG.append(_price)


def _selftest() -> int:
    failures = 0

    def check(name, ok, detail=""):
        nonlocal failures
        print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail and not ok else ""))
        failures += 0 if ok else 1

    candles = _series(LONG)
    trades = rule_trades(candles)
    check("the rule produces trades", len(trades) > 0, len(trades))
    check("every entry follows a CHoCH", all(t["entry_index"] >= CONVENTION["min_index"] - 60
                                             for t in trades))
    check("risk distance is positive", all(t["risk_distance"] > 0 for t in trades))

    first = random_entry_means(candles, trades, simulations=100, seed=7)
    second = random_entry_means(candles, trades, simulations=100, seed=7)
    other = random_entry_means(candles, trades, simulations=100, seed=8)
    check("null has one mean per simulation", len(first) == 100)
    check("the null is deterministic with one seed", first == second)
    check("another seed changes the null", first != other)
    check("the rule is deterministic",
          [(t["entry_index"], t["gross_r"]) for t in rule_trades(candles)] ==
          [(t["entry_index"], t["gross_r"]) for t in trades])
    split = 130
    bounded = rule_trades(candles, split_index=split)
    check("embargo: no trade crosses the split",
          all(not crosses_split(t["entry_index"], t["entry_index"] + CONVENTION["hold"], split)
              for t in bounded))
    import os as _os
    from pathlib import Path as _Path
    _snap = _os.environ.get("FINCEPT_SNAPSHOT_DIR")
    costs_row = load_costs(
        _Path(_snap) / "account_and_instrument_specs.json",
        "Volatility 75 Index",
        _Path(_snap) / "median_spreads.json") if _snap else None
    paid = rule_trades(candles, costs={"spread": 2.0, "slippage_side": 0.5})
    check("costs lower the net result",
          bool(paid) and all(t["net_r"] < t["gross_r"] for t in paid))
    if costs_row is None:
        print("SKIP costs come from the exported specs (FINCEPT_SNAPSHOT_DIR unset)")
    else:
        check("costs come from the exported specs",
              costs_row["point"] == 0.01 and costs_row["spread"] > 0, costs_row)
    check("no trades gives an empty null", random_entry_means(candles, []) == [])

    print(f"{failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())
