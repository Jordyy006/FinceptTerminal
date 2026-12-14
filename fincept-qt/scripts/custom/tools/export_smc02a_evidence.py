#!/usr/bin/env python3
"""SMC-02A evidence export (manifest version 5, V4.1) - READ ONLY.

Per-family windows, overview + zooms, strict controls, manifest and hashes.
No order, no SMC engine change, MT5 read-only.

    python export_smc02a_evidence.py \
        --annotation SMC-02A_ANNOTATION_SET.json \
        --out SMC-02A_EVIDENCE [--exclude CASE-03]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_VERSION = 5  # V4.1: local-only liquidity zooms, locked axes
TIMEFRAME_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "H1": 60, "H4": 240, "D1": 1440}
CSV_FIELDS = ["symbol", "timeframe", "timestamp_open_utc", "open", "high", "low",
              "close", "tick_volume", "spread", "real_volume"]
PRE_STRUCTURE = 60
PRE_LIQUIDITY = 30
PRE_ZONE = 60
ZOOM_HALF = 30
SINGLE_CHART_MAX = 260


def utc(value: str) -> datetime:
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError(f"timezone-less datetime refused: {value!r}")
    return moment.astimezone(timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_candles(symbol: str, timeframe: str, start: datetime, end: datetime) -> list[dict]:
    import MetaTrader5 as mt5  # type: ignore

    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        info = mt5.symbol_info(symbol)
        if info is None:
            raise RuntimeError(f"unknown symbol {symbol}: {mt5.last_error()}")
        if not info.visible:
            # Strictly read-only: never change Market Watch from an export.
            raise RuntimeError(
                f"{symbol} is not selected in Market Watch; refusing to change the terminal state")
        rates = mt5.copy_rates_range(symbol, getattr(mt5, f"TIMEFRAME_{timeframe}"), start, end)
        if rates is None or len(rates) == 0:
            raise RuntimeError(f"no rates for {symbol} {timeframe}: {mt5.last_error()}")
        return [{name: row[name] for name in rates.dtype.names} for row in rates]
    finally:
        mt5.shutdown()


def write_csv(path: Path, symbol: str, timeframe: str, candles: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(",".join(CSV_FIELDS) + "\n")
        for row in candles:
            opened = datetime.fromtimestamp(int(row["time"]), tz=timezone.utc)
            handle.write(",".join([
                symbol, timeframe, iso(opened),
                f"{row['open']:.5f}", f"{row['high']:.5f}", f"{row['low']:.5f}",
                f"{row['close']:.5f}", str(int(row.get("tick_volume", 0))),
                str(int(row.get("spread", 0))), str(int(row.get("real_volume", 0))),
            ]) + "\n")


def validate_candles(candles: list[dict], minutes: int) -> None:
    for previous, current in zip(candles, candles[1:]):
        if current["opened"] - previous["opened"] != timedelta(minutes=minutes):
            raise SystemExit(f"refusing: candle gap {previous['opened']} -> {current['opened']}")
    if len({candle["opened"] for candle in candles}) != len(candles):
        raise SystemExit("refusing: duplicated candle timestamps")


def marker_opens(case: dict) -> list[datetime]:
    if case["task"] == "structure_events":
        return [utc(case["at_utc"])]
    if case["task"] == "liquidity_pool":
        return [utc(case["swing_a"]["formed_at_utc"]), utc(case["swing_b"]["formed_at_utc"])]
    return [utc(case["created_at_utc"])]


def effective_cutoff(case: dict, minutes: int) -> datetime:
    if case["task"] == "structure_events":
        return utc(case["at_utc"]) + timedelta(minutes=minutes)
    if case["task"] == "liquidity_pool":
        confirmed = max(utc(case["swing_a"]["confirmed_at_utc"]),
                        utc(case["swing_b"]["confirmed_at_utc"]))
        return confirmed + timedelta(minutes=minutes)
    return utc(case["chart_spec"]["cutoff_utc"])


def render_chart(path: Path, case: dict, rows: list[dict], cutoff: datetime, minutes: int,
                 symbol: str, timeframe: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    figure, axes = plt.subplots(figsize=(11, 5))
    width = 0.6 * minutes / 1440
    for row in rows:
        x = mdates.date2num(row["opened"])
        colour = "#2e7d32" if row["close"] >= row["open"] else "#c62828"
        axes.plot([x, x], [row["low"], row["high"]], color=colour, linewidth=0.7)
        body = max(abs(row["close"] - row["open"]), 1e-9)
        axes.add_patch(Rectangle((x - width / 2, min(row["open"], row["close"])),
                                width, body, color=colour))
    visible_start, visible_end = rows[0]["opened"], rows[-1]["opened"]
    if case["task"] == "structure_events":
        target = utc(case["at_utc"])
        axes.axvspan(mdates.date2num(target), mdates.date2num(target + timedelta(minutes=minutes)),
                     color="#1565c0", alpha=0.18)
    elif case["task"] == "liquidity_pool":
        # Only markers inside THIS window: a distant axvline would stretch the
        # x axis and turn a zoom into a non-zoom.
        for label, key in (("A", "swing_a"), ("B", "swing_b")):
            moment = utc(case[key]["formed_at_utc"])
            if not (visible_start <= moment <= visible_end):
                continue
            axes.axvline(mdates.date2num(moment), color="#6a1b9a", linestyle=":", linewidth=1.0)
            axes.annotate(label, (mdates.date2num(moment), axes.get_ylim()[1]),
                          textcoords="offset points", xytext=(2, -10), fontsize=8,
                          color="#6a1b9a")
    else:
        # The rectangle never starts before the visible window.
        created = max(utc(case["created_at_utc"]), visible_start)
        end_x = mdates.date2num(min(cutoff, rows[-1]["opened"] + timedelta(minutes=minutes)))
        axes.add_patch(Rectangle((mdates.date2num(created), case["zone_low"]),
                                max(end_x - mdates.date2num(created), 0.0),
                                case["zone_high"] - case["zone_low"],
                                color="#1565c0", alpha=0.15))
    # Lock the horizontal range to the window: no marker can widen it.
    axes.set_xlim(mdates.date2num(visible_start) - width,
                  mdates.date2num(visible_end) + width)
    axes.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    axes.xaxis.set_major_locator(mdates.AutoDateLocator())
    for label in axes.get_xticklabels():
        label.set_rotation(30)
        label.set_fontsize(7)
    axes.set_title(f"{case['id']} - {symbol} {timeframe} - cutoff {iso(cutoff)} UTC",
                   fontsize=9)
    axes.grid(alpha=0.2)
    axes.set_xlabel("UTC")
    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=120)
    plt.close(figure)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--annotation", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--exclude", action="append", default=[])
    args = parser.parse_args(argv)

    annotation = json.loads(args.annotation.read_text(encoding="utf-8"))
    meta = annotation["meta"]
    cases = annotation["cases"]
    symbol, timeframe = meta["symbol"], meta["timeframe"]
    minutes = TIMEFRAME_MINUTES[timeframe]
    start = utc(meta["start_utc"])
    end = utc(meta["end_utc"]) + timedelta(minutes=minutes)

    raw = fetch_candles(symbol, timeframe, start, end)
    end_open = end - timedelta(minutes=minutes)
    rows = [row for row in raw
            if start <= datetime.fromtimestamp(int(row["time"]), tz=timezone.utc) <= end_open]
    if len(rows) != int(meta["bars_count"]):
        raise SystemExit(f"refusing: {len(rows)} candles, expected {meta['bars_count']}")
    candles = [{"opened": datetime.fromtimestamp(int(row["time"]), tz=timezone.utc),
                "open": float(row["open"]), "high": float(row["high"]),
                "low": float(row["low"]), "close": float(row["close"])} for row in rows]
    validate_candles(candles, minutes)
    by_open = {candle["opened"]: index for index, candle in enumerate(candles)}

    csv_path = args.out / "candles" / f"{symbol.replace(' ', '_')}_{timeframe}_{len(candles)}.csv"
    write_csv(csv_path, symbol, timeframe, rows)

    manifest_path = args.out / "evidence_manifest.json"
    previous = (json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest_path.exists() else {})
    previous_charts = previous.get("charts", {})

    charts = {}
    for case in cases:
        if case["id"] in args.exclude:
            case["chart_spec"]["excluded_reason"] = "excluded by the operator (insufficient history)"
            case["chart_spec"]["image_sha256"] = None
            case["chart_spec"]["supplementary_images"] = []
            continue
        case["chart_spec"].pop("excluded_reason", None)

        markers = marker_opens(case)
        for marker in markers:
            if marker not in by_open:
                raise SystemExit(f"refusing: marker {iso(marker)} is not an exact candle in {case['id']}")
        cutoff = effective_cutoff(case, minutes)
        closed = [index for index, candle in enumerate(candles)
                  if candle["opened"] + timedelta(minutes=minutes) <= cutoff]
        if not closed:
            raise SystemExit(f"refusing: no closed candle before {iso(cutoff)} in {case['id']}")
        last = closed[-1]
        if case["task"] == "structure_events":
            first = max(0, by_open[markers[0]] - PRE_STRUCTURE)
        elif case["task"] == "liquidity_pool":
            first = max(0, min(by_open[m] for m in markers) - PRE_LIQUIDITY)
        else:
            first = max(0, by_open[markers[0]] - PRE_ZONE)
        if any(not (first <= by_open[m] <= last) for m in markers):
            raise SystemExit(f"refusing: a marker is outside the window in {case['id']}")
        # Real check (V3 compared last with itself): the last visible candle
        # must close exactly at the cutoff, no earlier and no later.
        actual_last_close = candles[last]["opened"] + timedelta(minutes=minutes)
        if actual_last_close != cutoff:
            raise SystemExit(
                f"refusing: last close {iso(actual_last_close)} does not equal "
                f"cutoff {iso(cutoff)} in {case['id']}")

        chart_dir = args.out / "charts"
        chart_dir.mkdir(parents=True, exist_ok=True)
        roles = {"overview": (first, last)}
        if last - first + 1 > SINGLE_CHART_MAX:
            for position, marker in enumerate(markers):
                anchor = by_open[marker]
                zoom_first = max(first, anchor - ZOOM_HALF)
                zoom_last = min(last, anchor + ZOOM_HALF)
                roles[f"zoom_{position + 1}_{'AB'[position] if len(markers) > 1 else 'target'}"] = (
                    zoom_first, zoom_last)
            if case["task"] == "zone_state":
                # The state is judged at the cutoff: show the last 60 bars too.
                roles["zoom_evaluation"] = (max(first, last - 59), last)

        images = {}
        for role, (window_first, window_last) in roles.items():
            suffix = "" if role == "overview" else f"_{role}"
            final = chart_dir / f"{case['id']}{suffix}.png"
            temporary = chart_dir / f"{case['id']}{suffix}.tmp.png"
            render_chart(temporary, case, candles[window_first:window_last + 1], cutoff,
                         minutes, symbol, timeframe)
            digest = sha256_file(temporary)
            previous_entry = previous_charts.get(case["id"], {})
            previous_digest = (previous_entry.get("images", {}).get(role, {}) or {}).get("sha256")
            if previous_digest and previous_digest != digest \
                    and previous.get("script_version") == SCRIPT_VERSION:
                temporary.unlink(missing_ok=True)
                raise SystemExit(f"refusing: {final.name} changed without a script version bump")
            os.replace(temporary, final)
            images[role] = {"file": final.name, "sha256": digest,
                            "first_open_utc": iso(candles[window_first]["opened"]),
                            "last_open_utc": iso(candles[window_last]["opened"]),
                            "last_close_utc": iso(candles[window_last]["opened"]
                                                  + timedelta(minutes=minutes)),
                            "n_bars": window_last - window_first + 1}

        case["chart_spec"]["cutoff_utc"] = iso(cutoff)
        case["chart_spec"]["image_sha256"] = images["overview"]["sha256"]
        case["chart_spec"]["visible_candles"] = images["overview"]["n_bars"]
        case["chart_spec"]["supplementary_images"] = [
            {"role": role, "file": entry["file"], "sha256": entry["sha256"]}
            for role, entry in images.items() if role != "overview"]
        if case["task"] == "liquidity_pool":
            case["latest_confirmation_bar_open_utc"] = iso(
                max(utc(case["swing_a"]["confirmed_at_utc"]),
                    utc(case["swing_b"]["confirmed_at_utc"])))
        case["evaluation_cutoff_utc"] = iso(cutoff)
        charts[case["id"]] = {
            "images": images,
            "cutoff_utc": iso(cutoff),
            "markers": [iso(m) for m in markers],
            "target_open_utc": iso(utc(case["at_utc"])) if case["task"] == "structure_events" else None,
            "window_minutes": minutes,
            "window_rule": "structure: target-60..target; liquidity: oldest swing-30..cutoff; "
                           "zone: creation-60..cutoff; zooms of +/-30 when > 260 bars; "
                           "zone zoom_evaluation = last 60 bars before the cutoff",
        }

    for case in cases:
        payload = {k: v for k, v in case.items()
                   if k not in ("answer", "annotation_status", "rationale", "case_sha256")}
        case["case_sha256"] = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    active = [case for case in cases if not case["chart_spec"].get("excluded_reason")]
    meta["split_counts"] = {"calibration": sum(1 for c in cases if c["split"] == "calibration"),
                            "validation": sum(1 for c in cases if c["split"] == "validation")}
    meta["split_counts_active"] = {
        "calibration": sum(1 for c in active if c["split"] == "calibration"),
        "validation": sum(1 for c in active if c["split"] == "validation")}
    meta["excluded_cases"] = [case["id"] for case in cases
                              if case["chart_spec"].get("excluded_reason")]
    meta["known_limits"] = [
        "Only 10 liquidity pairs, all high-high; no maximum swing-to-swing window is enforced yet.",
        "Zone cases are all order blocks; no FVG zone case yet.",
        "No clearly negative liquidity pair above 0.25 ATR in this set.",
        "CASE-03 is excluded from annotation (insufficient history) but kept for traceability.",
        "Charts are cut at each case cutoff; the full candle CSV is not part of the blind package.",
        "Zone charts end at the evaluation cutoff; the zone origin is visible only when within the window."]

    manifest = {
        "script_version": SCRIPT_VERSION,
        "source_csv": csv_path.name,
        "source_csv_sha256": sha256_file(csv_path),
        "symbol": symbol,
        "timeframe": timeframe,
        "period_first_bar_open_utc": iso(candles[0]["opened"]),
        "period_last_bar_open_utc": iso(candles[-1]["opened"]),
        "period_last_bar_close_utc": iso(candles[-1]["opened"] + timedelta(minutes=minutes)),
        "candles_exported": len(candles),
        "candle_continuity": f"{minutes} minutes, no gap, no duplicate",
        "excluded_cases": list(args.exclude),
        "charts": charts,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    args.annotation.write_text(json.dumps(annotation, indent=2, ensure_ascii=False) + "\n",
                               encoding="utf-8")
    total_images = sum(len(entry["images"]) for entry in charts.values())
    print(f"exported {len(candles)} candles and {total_images} charts "
          f"for {len(charts)} cases to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
