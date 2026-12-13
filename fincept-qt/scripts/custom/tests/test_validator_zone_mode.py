"""Validator zone_mode: legacy default, strict presence from 02B-1a lifecycle."""

import sys

from _harness import mk, run

from validator import CAUTION, REJECT, VALID, validate, validate_roles

CANDLES = {"M15": mk([1.0, 1.1, 1.2, 1.1, 1.3], "EURUSD", "M15")}


def snap(zones=(), lifecycle=None, unique=None, structure=()):
    result = {"structure": list(structure), "order_blocks": list(zones), "fvgs": [],
              "liquidity": {}, "displacement": [], "session": "london"}
    if lifecycle is not None:
        result["zone_lifecycle"] = lifecycle
    if unique is not None:
        result["order_blocks_unique"] = unique
    return result


def test_legacy_is_default_and_unchanged():
    data = snap(zones=[{"created_index": 4}])
    spec = {"require": {"zone": "order_block"}}
    assert validate(CANDLES, {"M15": data}, spec)["status"] == VALID
    assert validate(CANDLES, {"M15": data}, spec, zone_mode="legacy")["status"] == VALID


def test_strict_invalidated_zone_is_missing_not_reject():
    data = snap(zones=[{"created_index": 4}], unique=[{"origin_index": 4}],
                lifecycle=[{"block": {"origin_index": 4}, "state": "invalidated"}])
    result = validate(CANDLES, {"M15": data}, {"require": {"zone": "order_block"}},
                      zone_mode="strict")
    assert result["status"] == CAUTION, result
    assert any("no order_block zone" in reason for reason in result["reasons"])


def test_strict_touched_zone_stays_present():
    data = snap(zones=[{"created_index": 4}], unique=[{"origin_index": 4}],
                lifecycle=[{"block": {"origin_index": 4}, "state": "touched"}])
    assert validate(CANDLES, {"M15": data}, {"require": {"zone": "order_block"}},
                    zone_mode="strict")["status"] == VALID


def test_strict_refuses_missing_lifecycle():
    data = snap(zones=[{"created_index": 4}])
    try:
        validate(CANDLES, {"M15": data}, {"require": {"zone": "order_block"}},
                 zone_mode="strict")
        assert False, "strict accepted a legacy snapshot"
    except RuntimeError as exc:
        assert "zone_lifecycle" in str(exc)


def test_fvg_is_unchanged_in_strict():
    data = snap(lifecycle=[], unique=[])
    data["fvgs"] = [{"created_index": 3}]
    assert validate(CANDLES, {"M15": data}, {"require": {"zone": "fvg"}},
                    zone_mode="strict")["status"] == VALID


def test_unknown_mode_is_rejected():
    data = snap(zones=[{"created_index": 4}])
    try:
        validate(CANDLES, {"M15": data}, {}, zone_mode="garbage")
        assert False, "unknown mode accepted"
    except ValueError:
        pass


def test_validate_roles_accepts_zone_mode():
    data = snap(zones=[{"created_index": 4}], unique=[{"origin_index": 4}],
                lifecycle=[{"block": {"origin_index": 4}, "state": "invalidated"}])
    spec = {"require": {"zone": "order_block"}}
    legacy = validate_roles(CANDLES, {"M15": data}, spec)
    strict = validate_roles(CANDLES, {"M15": data}, spec, zone_mode="strict")
    # The overall status includes the missing timeframes: assert the M15 role.
    assert legacy["roles"]["setup"]["status"] == VALID, legacy
    assert strict["roles"]["setup"]["status"] == CAUTION, strict


if __name__ == "__main__":
    sys.exit(run(globals()))
