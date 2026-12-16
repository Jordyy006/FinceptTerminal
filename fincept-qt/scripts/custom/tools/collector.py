#!/usr/bin/env python3
"""Fixed-range historical collector core (FQI-002-04A), fixture-tested only.

No MT5 adapter lives here: the data source is injected (FixtureSource in
tests). The collector enforces an exact UTC [start, end) range, keeps raw
fields without substitution, applies a frozen catalog, reports quality
issues without fixing anything, and writes deterministic exports plus a
SHA-256 manifest. Open candles are exported but never signal-eligible.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

TIMEFRAME_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "H1": 60, "H4": 240}
CSV_COLUMNS = ("symbol", "timeframe", "timestamp_utc", "open", "high", "low",
               "close", "tick_volume", "spread_points", "real_volume", "is_closed")


class FixtureSource:
    """Injected source backed by in-memory rows (tests only, no I/O)."""

    def __init__(self, rows):
        self._rows = list(rows)

    def fetch(self, symbol, timeframe, start_utc, end_utc):
        return [dict(r) for r in self._rows
                if r.get("symbol") == symbol and r.get("timeframe") == timeframe]

    def fetch_all(self, timeframe, start_utc, end_utc):
        return [dict(r) for r in self._rows if r.get("timeframe") == timeframe]


def _parse_ts(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else None


def _fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def catalog_hash(catalog: dict) -> str:
    canon = json.dumps(catalog, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def collect(source, catalog, start_utc, end_utc, out_dir,
            collection_id="fixture-test-001"):
    """Collect [start_utc, end_utc) for catalog symbols; write exports.

    Returns the manifest dict. Only closed candles fully inside the range
    enter the signal-eligible view; open/partial/out-of-range candles are
    counted in the quality report, never silently dropped without trace.
    """
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start_utc/end_utc must be timezone-aware")
    start_utc = start_utc.astimezone(timezone.utc)
    end_utc = end_utc.astimezone(timezone.utc)
    if end_utc <= start_utc:
        raise ValueError("end_utc must be after start_utc")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    quality = {"errors": [], "excluded_uncatalogued": [], "duplicates": [],
               "gaps": [], "partial_or_open": 0, "outside_range": 0,
               "invalid_rows": 0}
    artifacts = {}
    per_symbol = {}

    for symbol in sorted(catalog):
        meta = catalog[symbol]
        for timeframe in meta["timeframes"]:
            step = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
            raw_rows = (source.fetch_all(timeframe, start_utc, end_utc)
                        if hasattr(source, "fetch_all")
                        else source.fetch(symbol, timeframe, start_utc, end_utc))
            kept, seen = [], set()
            for row in raw_rows:
                if row.get("symbol") != symbol:
                    quality["excluded_uncatalogued"].append(
                        {"symbol": row.get("symbol"), "timeframe": timeframe})
                    continue
                ts = _parse_ts(row.get("timestamp_utc"))
                if ts is None:
                    quality["invalid_rows"] += 1
                    quality["errors"].append(
                        f"{symbol} {timeframe}: invalid timestamp {row.get('timestamp_utc')!r}")
                    continue
                delta = end_utc - ts
                fully_inside = ts >= start_utc and ts + step <= end_utc
                if not fully_inside:
                    if ts >= start_utc and ts < end_utc:
                        quality["partial_or_open"] += 1
                    else:
                        quality["outside_range"] += 1
                    continue
                key = _fmt_ts(ts)
                if key in seen:
                    quality["duplicates"].append({"symbol": symbol,
                                                   "timeframe": timeframe,
                                                   "timestamp_utc": key})
                    continue
                seen.add(key)
                o, h, l, c = (row.get("open"), row.get("high"),
                              row.get("low"), row.get("close"))
                if not all(_is_number(v) for v in (o, h, l, c)):
                    quality["invalid_rows"] += 1
                    quality["errors"].append(f"{symbol} {timeframe} {key}: non-numeric OHLC")
                    continue
                if h < l or o > h or o < l or c > h or c < l:
                    quality["invalid_rows"] += 1
                    quality["errors"].append(f"{symbol} {timeframe} {key}: inconsistent OHLC")
                    continue
                spread = row.get("spread_points")
                if spread is None or not _is_number(spread) or spread < 0:
                    quality["errors"].append(f"{symbol} {timeframe} {key}: missing/invalid spread")
                kept.append(dict(row))
            kept.sort(key=lambda r: _parse_ts(r["timestamp_utc"]))
            # Timings: only count expected slots from first kept-eligible start.
            expected_start = start_utc
            for row in kept:
                ts = _parse_ts(row["timestamp_utc"])
                if ts > expected_start:
                    quality["gaps"].append({"symbol": symbol, "timeframe": timeframe,
                                            "from_utc": _fmt_ts(expected_start),
                                            "to_utc": _fmt_ts(ts)})
                expected_start = ts + step
            eligible = [r for r in kept if r.get("is_closed") is True]
            per_symbol.setdefault(symbol, {})[timeframe] = {
                "rows": len(kept), "signal_eligible": len(eligible),
                "first_utc": _fmt_ts(_parse_ts(kept[0]["timestamp_utc"])) if kept else None,
                "last_utc": _fmt_ts(_parse_ts(kept[-1]["timestamp_utc"])) if kept else None,
            }
            if kept:
                buf = io.StringIO()
                w = csv.writer(buf, lineterminator="\n")
                w.writerow(CSV_COLUMNS)
                for r in kept:
                    w.writerow([
                        symbol, timeframe, _fmt_ts(_parse_ts(r["timestamp_utc"])),
                        repr(float(r["open"])), repr(float(r["high"])),
                        repr(float(r["low"])), repr(float(r["close"])),
                        r.get("tick_volume"),
                        r.get("spread_points") if _is_number(r.get("spread_points")) else "",
                        r.get("real_volume") if r.get("real_volume") is not None else "",
                        "true" if r.get("is_closed") is True else "false",
                    ])
                name = f"{symbol.replace(' ', '_').replace('/', '_')}_{timeframe}.csv"
                (out / name).write_text(buf.getvalue(), encoding="utf-8", newline="")
                artifacts[name] = hashlib.sha256((out / name).read_bytes()).hexdigest()

    frozen = {"catalog": catalog, "catalog_sha256": catalog_hash(catalog)}
    (out / "catalog.json").write_text(
        json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    artifacts["catalog.json"] = hashlib.sha256((out / "catalog.json").read_bytes()).hexdigest()
    (out / "quality.json").write_text(
        json.dumps(quality, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    artifacts["quality.json"] = hashlib.sha256((out / "quality.json").read_bytes()).hexdigest()

    manifest = {
        "collection_id": collection_id,
        "start_utc": _fmt_ts(start_utc),
        "end_utc": _fmt_ts(end_utc),
        "catalog_sha256": catalog_hash(catalog),
        "symbols": sorted(catalog),
        "per_symbol": per_symbol,
        "quality": {
            "errors": quality["errors"],
            "excluded_uncatalogued": quality["excluded_uncatalogued"],
            "duplicates": quality["duplicates"],
            "gaps": quality["gaps"],
            "partial_or_open": quality["partial_or_open"],
            "outside_range": quality["outside_range"],
            "invalid_rows": quality["invalid_rows"],
        },
        "artifacts_sha256": dict(sorted(artifacts.items())),
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest
