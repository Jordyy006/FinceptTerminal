"""SMC overlay primitives: layer shape, toggles and no-look-ahead."""

import sys

from _harness import mk, run

from overlay import LAYER_ORDER, build_overlay

SERIES = [
    100, 100.5, 101, 100.8, 99.5, 99, 98.5, 99.2, 100, 101, 102, 103,
    102.5, 101.5, 100.5, 99.5, 98.5, 98, 99, 100, 101, 102, 103, 104,
    103.5, 102.5, 101.5, 100.5, 100, 101, 102, 103, 104, 105, 106, 105.5,
    104.5, 103.5, 102.5, 103.5,
]
INDEX_FIELDS = ("index", "start_index", "end_index", "from_index", "to_index", "confirmed_index")


def test_layers_shape():
    out = build_overlay(mk(SERIES))
    ids = [layer["id"] for layer in out["layers"]]
    assert ids == list(LAYER_ORDER), ids
    assert out["last_index"] == len(SERIES) - 1
    assert out["summary"]["structure"] >= 1, out["summary"]
    for layer in out["layers"]:
        assert layer["count"] == len(layer["items"])
        assert layer["visible"] is True


def test_layer_toggle():
    out = build_overlay(mk(SERIES), layers=["structure", "fvg"])
    assert [layer["id"] for layer in out["layers"]] == ["structure", "fvg"]
    assert out["summary"].get("order_blocks") is None


def test_no_lookahead_on_every_prefix():
    candles = mk(SERIES)
    for k in range(1, len(candles) + 1):
        out = build_overlay(candles[:k])
        for layer in out["layers"]:
            for item in layer["items"]:
                for key in INDEX_FIELDS:
                    value = item.get(key)
                    if value is None:
                        continue
                    assert 0 <= int(value) <= k - 1, (k, layer["id"], key, value)
                assert int(item.get("confirmed_index", 0)) <= k - 1, (k, layer["id"], item)


def test_past_detections_are_stable():
    """Adding future candles must not change past structure/zones/markers.

    premium_discount is deliberately excluded: it is a measurement of the
    visible right edge, so it changes as the edge moves (like the swept flag).
    """
    stable_layers = ("structure", "order_blocks", "fvg", "displacement")
    candles = mk(SERIES)
    full = build_overlay(candles)
    for k in (10, 20, 30):
        prefix = build_overlay(candles[:k])
        for layer_full, layer_prefix in zip(full["layers"], prefix["layers"]):
            if layer_full["id"] not in stable_layers:
                continue
            old = [it for it in layer_full["items"] if it["confirmed_index"] < k]
            assert layer_prefix["items"] == old, (k, layer_full["id"])


def test_empty_input():
    out = build_overlay([])
    assert out["last_index"] == -1
    assert all(layer["count"] == 0 for layer in out["layers"])


def test_provisional_overlay_is_separate():
    from overlay import provisional_overlay

    closed = mk([100, 100.5, 101, 100.5, 100, 100.5, 101, 101.5, 102])
    forming = mk([100, 100.5, 101, 100.5, 100, 100.5, 101, 101.5, 102, 106])[-1]
    provisional = provisional_overlay(closed, forming)
    assert provisional, "a strong forming candle should produce provisional detections"
    confirmed = build_overlay(closed)
    confirmed_count = sum(layer["count"] for layer in confirmed["layers"])
    for item in provisional:
        assert item["provisional"] is True
        assert item["confirmed_index"] >= len(closed)
        assert item["layer"] != "premium_discount"
    # Nothing provisional is part of the confirmed overlay.
    assert confirmed_count == sum(layer["count"] for layer in confirmed["layers"])
    assert provisional_overlay(closed, None) == []


if __name__ == "__main__":
    sys.exit(run(globals()))
