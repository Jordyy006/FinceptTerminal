"""Journal performance metrics and durable SQLite storage."""

import sys
import tempfile
from pathlib import Path

from _harness import run

from performance import max_drawdown, performance, profit_factor
from store import JournalStore

ROWS = [
    {"symbol": "EURUSD", "session": "london", "timeframe": "M15", "setup": "sweep", "r_multiple": 2.0, "executed": True},
    {"symbol": "EURUSD", "session": "asia", "timeframe": "H1", "setup": "ob", "r_multiple": -1.0, "executed": True},
    {"symbol": "GBPUSD", "session": "london", "timeframe": "M15", "setup": "sweep", "r_multiple": 3.0, "executed": True},
    {"symbol": "GBPUSD", "session": "newyork", "timeframe": "M5", "setup": "fvg", "r_multiple": -2.0, "executed": True},
    {"symbol": "USDJPY", "session": "london", "timeframe": "M15", "setup": "sweep", "r_multiple": 0.5, "executed": True},
    {"symbol": "USDJPY", "session": "london", "timeframe": "M15", "setup": "sweep", "r_multiple": 9.0, "executed": False},
]


def test_core_metrics():
    out = performance(ROWS)
    assert out["trades"] == 5
    assert out["wins"] == 3 and out["losses"] == 2
    assert abs(out["total_r"] - 2.5) < 1e-9
    assert abs(out["expectancy_r"] - 0.5) < 1e-9
    assert abs(out["win_rate"] - 0.6) < 1e-9
    assert abs(out["profit_factor"] - 5.5 / 3.0) < 1e-9
    assert out["profit_factor_infinite"] is False
    assert out["max_win_streak"] == 1
    assert out["max_loss_streak"] == 1


def test_drawdown():
    dd = max_drawdown([0, 2, 1, 4, 2, 2.5])
    assert dd["max_drawdown_r"] == 2.0
    assert dd["peak_r"] == 4.0 and dd["trough_r"] == 2.0
    out = performance(ROWS)
    assert out["max_drawdown_r"] == 2.0


def test_groups():
    out = performance(ROWS)
    assert abs(out["by_instrument"]["EURUSD"]["total_r"] - 1.0) < 1e-9
    assert abs(out["by_instrument"]["GBPUSD"]["total_r"] - 1.0) < 1e-9
    assert abs(out["by_session"]["london"]["total_r"] - 5.5) < 1e-9
    assert out["by_timeframe"]["M15"]["trades"] == 3
    assert out["by_setup"]["sweep"]["trades"] == 3


def test_equity_curve_and_percent_drawdown():
    out = performance(ROWS, start_equity=10000, risk_pct=1.0)
    assert out["equity_curve"][0] == 10200.0
    assert abs(out["equity_curve"][-1] - 10250.0) < 1e-9
    assert abs(out["max_drawdown_pct"] - (200.0 / 10400.0 * 100.0)) < 1e-9


def test_no_loss_case_is_json_safe():
    pf, infinite = profit_factor([1.0, 2.0])
    assert pf is None and infinite is True
    out = performance([{"r_multiple": 1.0, "executed": True}])
    assert out["profit_factor"] is None
    assert out["profit_factor_infinite"] is True


def test_empty():
    assert performance([]) == {"trades": 0}
    assert performance([{"r_multiple": 1.0, "executed": False}]) == {"trades": 0}


def test_store_roundtrip_and_idempotence():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "journal.db"
        with JournalStore(db) as store:
            entry = dict(ROWS[0], external_id="mt5:1", timestamp="2026-01-01T10:00:00Z")
            store.import_entries([entry], source="mt5")
            assert store.count() == 1
            # Same external id, corrected R: update, never duplicate.
            store.import_entries([dict(entry, r_multiple=2.5)], source="mt5")
            assert store.count() == 1
            rows = store.all()
            assert rows[0]["r_multiple"] == 2.5
            assert len(store.query(symbol="EURUSD")) == 1
            assert len(store.query(symbol="GBPUSD")) == 0
            stats = store.performance()
            assert stats["trades"] == 1
            assert abs(stats["total_r"] - 2.5) < 1e-9
        # Persisted across reopen.
        with JournalStore(db) as reopened:
            assert reopened.count() == 1


if __name__ == "__main__":
    sys.exit(run(globals()))
