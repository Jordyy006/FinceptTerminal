"""BRVM / UEMOA data provider (official public pages, no API key).

The former `brvmdata.org` host does not resolve. The official exchange site
publishes the same data as HTML tables; this module parses those tables with
the standard library only, so it works on a bare Python install.

Kinds:
    equities  -> /en/cours-actions/0       (48 listed equities)
    macro     -> /en/indices               (BRVM-30, sector indices, composite)
    sovereign -> /en/cours-obligations/0   (listed bonds)

Free access does not mean free redistribution — verify each source's licence
before sharing derived data. This provider only fetches and normalizes.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser

BASE = "https://www.brvm.org"
PAGES = {
    "equities": "/en/cours-actions/0",
    "macro": "/en/indices",
    "sovereign": "/en/cours-obligations/0",
}
USER_AGENT = "Mozilla/5.0 (compatible; FinceptQuant/1.0; personal research)"


class _TableParser(HTMLParser):
    """Collect every HTML table as a list of rows of cell strings."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._table: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag == "table":
            self._table = []
        elif self._table is not None and tag == "tr":
            self._row = []
        elif self._row is not None and tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("td", "th") and self._cell is not None:
            text = " ".join("".join(self._cell).split())
            if self._row is not None:
                self._row.append(text)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                assert self._table is not None
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _fetch(path: str) -> str:
    req = urllib.request.Request(BASE + path, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as response:
        return response.read().decode("utf-8", "replace")


def _num(value: str) -> float | None:
    """Parse BRVM numbers: '2 590', '1,57', '-5,94', '2 040 055 545 FCFA'."""
    text = (value or "").replace("\u00a0", " ").replace("\u202f", " ")
    text = re.sub(r"[^\d,.\-+]", "", text)
    if not text:
        return None
    text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _find_table(tables: list[list[list[str]]], required: tuple[str, ...]) -> list[list[str]] | None:
    for table in tables:
        if not table:
            continue
        header = [h.lower() for h in table[0]]
        if all(any(req in h for h in header) for req in required):
            return table
    return None


def _rows_to_dicts(table: list[list[str]]) -> list[dict]:
    header = table[0]
    out: list[dict] = []
    for row in table[1:]:
        if len(row) < len(header):
            row = row + [""] * (len(header) - len(row))
        out.append(dict(zip(header, row)))
    return out


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def equities() -> dict:
    tables = _parse(_fetch(PAGES["equities"]))
    table = _find_table(tables, ("symbol", "closing price"))
    if table is None:
        return {"error": "BRVM equities table not found", "url": BASE + PAGES["equities"]}
    rows = []
    for row in _rows_to_dicts(table):
        rows.append({
            "symbol": row.get("Symbol", "").strip(),
            "name": row.get("Name", "").strip(),
            "volume": _num(row.get("Volume", "")),
            "previous": _num(row.get("Previous price", "")),
            "open": _num(row.get("Opening price", "")),
            "close": _num(row.get("Closing price", "")),
            "change_pct": _num(row.get("Change (%)", "")),
        })
    return {"source": "BRVM", "kind": "equities", "fetched_at": _stamp(),
            "url": BASE + PAGES["equities"], "count": len(rows), "equities": rows}


def macro() -> dict:
    tables = _parse(_fetch(PAGES["macro"]))
    indices = []
    for table in tables:
        if not table:
            continue
        header = [h.lower() for h in table[0]]
        if not any("closing" in h for h in header) or not any("name" in h for h in header):
            continue
        for row in _rows_to_dicts(table):
            name = row.get("Name", "").strip()
            if not name:
                continue
            indices.append({
                "name": name,
                "previous": _num(row.get("Previous closing", "")),
                "close": _num(row.get("Closing", "")),
                "change_pct": _num(row.get("Change (%)", "")),
                "ytd_pct": _num(row.get("Year to Date Change", "")),
            })
    return {"source": "BRVM", "kind": "macro", "fetched_at": _stamp(),
            "url": BASE + PAGES["macro"], "count": len(indices), "indices": indices}


def sovereign() -> dict:
    tables = _parse(_fetch(PAGES["sovereign"]))
    table = _find_table(tables, ("symbol", "maturity date"))
    if table is None:
        return {"error": "BRVM bond table not found", "url": BASE + PAGES["sovereign"]}
    rows = []
    for row in _rows_to_dicts(table):
        rows.append({
            "symbol": row.get("Symbol", "").strip(),
            "name": row.get("Name", "").strip(),
            "issue_date": row.get("Issue date", "").strip(),
            "maturity_date": row.get("Maturity date", "").strip(),
            "price": _num(row.get("Daily Price", "")),
            "interest": _num(row.get("Interest", "")),
        })
    return {"source": "BRVM", "kind": "sovereign", "fetched_at": _stamp(),
            "url": BASE + PAGES["sovereign"], "count": len(rows), "bonds": rows}


def _parse(html: str) -> list[list[list[str]]]:
    parser = _TableParser()
    parser.feed(html)
    return parser.tables


def get(kind: str) -> dict:
    kind = (kind or "equities").lower()
    try:
        if kind == "equities":
            return equities()
        if kind in ("macro", "indices"):
            return macro()
        if kind in ("sovereign", "bonds"):
            return sovereign()
        return {"error": f"unsupported kind {kind!r}", "kinds": sorted(PAGES)}
    except Exception as exc:
        return {"error": f"{kind}: {exc}", "url": BASE + PAGES.get(kind, "")}


def main(argv: list[str] | None = None) -> int:
    kind = (argv or sys.argv[1:2] or ["equities"])[0]
    result = get(kind)
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
