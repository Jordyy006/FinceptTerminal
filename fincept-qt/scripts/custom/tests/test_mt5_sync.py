"""MT5 deal/order history -> journal mapping (pure, no MetaTrader5 needed)."""

import sys

from _harness import run

from mt5_sync import pair_deals, spec_from_symbol_info, stop_for, to_journal


def deal(ticket, position_id, entry, dtype, price, volume=1.0, profit=0.0,
         commission=0.0, swap=0.0, fee=0.0, time=1767225600, symbol="EURUSD", order=None):
    return {
        "ticket": ticket, "position_id": position_id, "entry": entry, "type": dtype,
        "price": price, "volume": volume, "profit": profit, "commission": commission,
        "swap": swap, "fee": fee, "time": time, "symbol": symbol,
        "order": order if order is not None else ticket, "reason": 0,
    }


DEALS = [
    deal(1, 101, 0, 0, 1.1000, profit=0.0, commission=-5.0, time=1000),
    deal(2, 101, 1, 1, 1.1050, profit=500.0, time=2000),
    deal(3, 102, 0, 1, 1.2000, time=1500, symbol="GBPUSD"),
    deal(4, 102, 1, 0, 1.1900, profit=100.0, time=2500, symbol="GBPUSD"),
]
ORDERS = [
    {"ticket": 1, "position_id": 101, "sl": 1.0950, "time_setup": 1000},
    {"ticket": 3, "position_id": 102, "sl": 0.0, "time_setup": 1500},
]


def test_pair_deals():
    trades = pair_deals(DEALS)
    assert len(trades) == 2
    first = trades[0]
    assert first["position_id"] == 101
    assert first["side"] == "buy"
    assert first["entry_price"] == 1.1000
    assert first["exit_price"] == 1.1050
    assert abs(first["pnl"] - 495.0) < 1e-9
    second = trades[1]
    assert second["side"] == "sell"
    assert second["symbol"] == "GBPUSD"
    assert second["closed_at"] == 2500


def test_open_position():
    trades = pair_deals([deal(9, 103, 0, 0, 1.3000, time=3000)])
    assert len(trades) == 1
    assert trades[0]["still_open"] is True
    assert trades[0]["exit_price"] is None


def test_stop_and_r_multiple():
    assert stop_for(101, ORDERS) == 1.0950
    assert stop_for(102, ORDERS) is None
    specs = {"EURUSD": {"contract_size": 100000}, "GBPUSD": {"contract_size": 100000}}
    entries = to_journal(pair_deals(DEALS), ORDERS, specs)
    eur = next(e for e in entries if e["symbol"] == "EURUSD")
    assert abs(eur["risk"] - 500.0) < 1e-9  # 0.005 * 1 lot * 100000
    assert abs(eur["r_multiple"] - 0.99) < 1e-9
    assert eur["external_id"] == "mt5:101"
    assert eur["executed"] is True
    gbp = next(e for e in entries if e["symbol"] == "GBPUSD")
    assert gbp["r_multiple"] is None  # no stop: never invented
    assert gbp["session"] in ("london", "newyork", "asia", "other")


def test_instrument_specifics_change_r():
    trade = pair_deals([deal(1, 201, 0, 0, 100.0), deal(2, 201, 1, 1, 101.0, profit=100.0)])
    orders = [{"ticket": 1, "position_id": 201, "sl": 99.0, "time_setup": 1}]
    fx = to_journal(trade, orders, {"EURUSD": {"contract_size": 100000}})[0]
    index = to_journal(trade, orders, {"EURUSD": {"contract_size": 1}})[0]
    assert abs(fx["r_multiple"] - 100.0 / (1.0 * 100000)) < 1e-12
    assert abs(index["r_multiple"] - 100.0 / 1.0) < 1e-12


def test_spec_from_symbol_info():
    spec = spec_from_symbol_info({"trade_contract_size": 100000, "point": 0.00001,
                                  "digits": 5, "trade_tick_size": 0.00001,
                                  "trade_tick_value": 1.0})
    assert spec["contract_size"] == 100000
    assert spec["digits"] == 5


def test_balance_deals_ignored():
    assert pair_deals([deal(1, 0, 0, 2, 0.0, profit=1000.0)]) == []


if __name__ == "__main__":
    sys.exit(run(globals()))
