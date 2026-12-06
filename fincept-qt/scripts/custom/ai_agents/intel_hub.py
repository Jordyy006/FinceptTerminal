"""Global Market Intelligence hub (P3.6).

Connectors over free sources, with cache, deduplication and provenance:

    GDELT    global news (reuses gdelt_provider)
    BRVM     West-African equities/indices (reuses brvm_provider)
    FRED     US/global macro series (free key via FRED_API_KEY)
    World Bank  development indicators (no key)
    ECB      European statistics (SDMX CSV, no key)
    IMF      IMF statistics (SDMX JSON, no key)
    BCEAO    West-African central bank (RSS)
    RSS      any official announcement feed

HTTP is injected (`http_get(url) -> str`), so parsing and the cache are tested
offline. Every item keeps source, timestamp, url and fetch time; nothing is
invented and an unreachable source becomes an error item, never a fake fact.
Synthetic indices are marked not applicable for macro factors.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

_CUSTOM_ROOT = Path(__file__).resolve().parents[1]
for _sub in ("data_providers", "data_providers/gdelt", "data_providers/brvm"):
    _p = str(_CUSTOM_ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

MACRO_CATEGORIES = ("fx", "index", "commodity", "crypto")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or _now()).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _http_get(url: str) -> str:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Fincept-Terminal/1.0"})
    with urllib.request.urlopen(req, timeout=30) as response:  # noqa: S310 - fixed https sources
        return response.read().decode("utf-8", "replace")


@dataclass
class IntelItem:
    source: str
    title: str
    summary: str = ""
    timestamp: str = ""
    url: str = ""
    tags: list = field(default_factory=list)
    fetched_at: str = ""

    def to_dict(self) -> dict:
        row = asdict(self)
        row["hash"] = hashlib.sha256(
            f"{self.source}|{self.title}|{self.timestamp}".encode("utf-8")).hexdigest()[:16]
        return row


class IntelHub:
    def __init__(self, cache_path=None, http_get=_http_get, ttl_seconds: int = 900,
                 now=_now):
        self.cache_path = Path(cache_path) if cache_path else None
        self.http_get = http_get
        self.ttl = ttl_seconds
        self.now = now
        self._cache: dict = {}
        if self.cache_path and self.cache_path.exists():
            try:
                self._cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self._cache = {}

    # ---- cache ----------------------------------------------------------
    def _cached(self, key: str, loader):
        entry = self._cache.get(key)
        if entry and (self.now().timestamp() - float(entry.get("ts", 0))) < self.ttl:
            return entry["payload"]
        payload = loader()
        self._cache[key] = {"ts": self.now().timestamp(), "payload": payload}
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self._cache, ensure_ascii=False),
                                       encoding="utf-8")
        return payload

    # ---- connectors -----------------------------------------------------
    def fred(self, series_id: str, api_key: str | None = None, limit: int = 5) -> list[IntelItem]:
        key = api_key or os.environ.get("FRED_API_KEY", "")
        if not key:
            raise ValueError("FRED_API_KEY is required for FRED (free key, never hardcoded)")
        url = ("https://api.stlouisfed.org/fred/series/observations?series_id="
               f"{quote(series_id)}&api_key={quote(key)}&file_type=json&sort_order=desc&limit={limit}")
        payload = self._cached(f"fred:{series_id}:{limit}",
                               lambda: json.loads(self.http_get(url)))
        items = []
        for row in payload.get("observations", []):
            value = row.get("value")
            if value in (None, "."):
                continue
            items.append(IntelItem(source="FRED", title=f"{series_id} {row.get('date')}",
                                   summary=f"value={value}", timestamp=str(row.get("date", "")),
                                   url=f"https://fred.stlouisfed.org/series/{series_id}",
                                   tags=["macro", series_id], fetched_at=_iso(self.now())))
        return items

    def world_bank(self, country: str, indicator: str, per_page: int = 5) -> list[IntelItem]:
        url = (f"https://api.worldbank.org/v2/country/{quote(country)}/indicator/"
               f"{quote(indicator)}?format=json&per_page={per_page}")
        payload = self._cached(f"worldbank:{country}:{indicator}:{per_page}",
                               lambda: json.loads(self.http_get(url)))
        rows = payload[1] if isinstance(payload, list) and len(payload) > 1 else []
        items = []
        for row in rows or []:
            if row.get("value") is None:
                continue
            name = (row.get("indicator") or {}).get("value", indicator)
            items.append(IntelItem(
                source="WorldBank", title=f"{name} {row.get('date')}",
                summary=f"{row.get('country', {}).get('value', country)}: {row['value']}",
                timestamp=str(row.get("date", "")), url="https://data.worldbank.org",
                tags=["macro", "worldbank", country.lower()], fetched_at=_iso(self.now())))
        return items

    def ecb(self, flow: str, key: str, limit: int = 10) -> list[IntelItem]:
        url = (f"https://data-api.ecb.europa.eu/service/data/{quote(flow)}/{quote(key)}"
               f"?format=csvdata&lastNObservations=1")
        text = self._cached(f"ecb:{flow}:{key}", lambda: self.http_get(url))
        items = []
        for row in list(csv.DictReader(io.StringIO(text)))[:limit]:
            period = row.get("TIME_PERIOD", "")
            value = row.get("OBS_VALUE", "")
            if not period or value == "":
                continue
            title = row.get("TITLE") or row.get("SERIES_NAME") or f"{flow} {key}"
            items.append(IntelItem(source="ECB", title=f"{title} {period}",
                                   summary=f"value={value}", timestamp=period,
                                   url="https://data.ecb.europa.eu",
                                   tags=["macro", "ecb"], fetched_at=_iso(self.now())))
        return items

    def imf(self, dataset: str, key: str, limit: int = 10,
            base_url: str | None = None) -> list[IntelItem]:
        # The legacy dataservices.imf.org host no longer resolves (2026). The
        # base stays configurable instead of hardcoding a guessed replacement.
        base = base_url or os.environ.get("IMF_SDMX_BASE",
                                          "https://dataservices.imf.org/REST/SDMX_JSON.svc")
        url = f"{base.rstrip('/')}/CompactData/{quote(dataset)}/{quote(key)}"
        payload = self._cached(f"imf:{dataset}:{key}", lambda: json.loads(self.http_get(url)))
        data_set = ((payload or {}).get("CompactData") or {}).get("DataSet") or {}
        series = data_set.get("Series") or []
        if isinstance(series, dict):
            series = [series]
        items = []
        for entry in series[:limit]:
            label = entry.get("@INDICATOR") or entry.get("@SERIES") or key
            observations = entry.get("Obs") or []
            if isinstance(observations, dict):
                observations = [observations]
            for obs in observations[-limit:]:
                items.append(IntelItem(
                    source="IMF", title=f"{label} {obs.get('@TIME_PERIOD')}",
                    summary=f"value={obs.get('@OBS_VALUE')}",
                    timestamp=str(obs.get("@TIME_PERIOD", "")),
                    url="https://data.imf.org", tags=["macro", "imf"],
                    fetched_at=_iso(self.now())))
        return items

    def rss(self, url: str, source: str = "RSS", tags=None, limit: int = 20) -> list[IntelItem]:
        text = self._cached(f"rss:{url}", lambda: self.http_get(url))
        root = ET.fromstring(text)  # noqa: S314 - trusted official feeds, parsed as data
        items = []
        for node in root.iter():
            if not node.tag.endswith("item") and not node.tag.endswith("entry"):
                continue
            def child(*names):
                for name in names:
                    for c in node:
                        if c.tag.endswith(name):
                            return (c.text or "").strip()
                return ""
            title = child("title")
            if not title:
                continue
            link = child("link")
            if not link:
                link_node = next((c for c in node if c.tag.endswith("link")), None)
                link = (link_node.attrib.get("href", "") if link_node is not None else "")
            items.append(IntelItem(source=source, title=title,
                                   summary=child("description", "summary"),
                                   timestamp=child("pubDate", "published", "updated"),
                                   url=link, tags=list(tags or ["news"]),
                                   fetched_at=_iso(self.now())))
            if len(items) >= limit:
                break
        return items

    def gdelt(self, query: str, maxrecords: int = 20) -> list[IntelItem]:
        from gdelt_provider import search
        result = self._cached(f"gdelt:{query}:{maxrecords}", lambda: search(query, maxrecords=maxrecords))
        if (result or {}).get("error"):
            raise RuntimeError(f"GDELT: {result['error']}")
        items = []
        for article in (result or {}).get("articles", [])[:maxrecords]:
            items.append(IntelItem(
                source="GDELT", title=str(article.get("title", "")),
                summary=str(article.get("seendate", "")),
                timestamp=str(article.get("seendate", "")),
                url=str(article.get("url", "")), tags=["news", "gdelt"],
                fetched_at=_iso(self.now())))
        return items

    def brvm(self) -> list[IntelItem]:
        from brvm_provider import equities
        result = self._cached("brvm:equities", lambda: equities())
        items = []
        for row in (result or {}).get("equities", [])[:20]:
            name = str(row.get("symbol") or row.get("name") or "BRVM")
            items.append(IntelItem(source="BRVM", title=name,
                                   summary=json.dumps(row, ensure_ascii=False),
                                   timestamp=str((result or {}).get("as_of", "")),
                                   url="https://www.brvm.org", tags=["africa", "brvm"],
                                   fetched_at=_iso(self.now())))
        return items

    def bceao(self, url: str = "https://www.bceao.int/fr/rss.xml") -> list[IntelItem]:
        return self.rss(url, source="BCEAO", tags=["africa", "bceao", "news"])

    # ---- orchestration --------------------------------------------------
    def collect(self, requests: list[dict]) -> dict:
        """requests: [{"source": "fred", "params": {...}}, ...]"""
        items, errors, sources = [], [], []
        for request in requests:
            source = request.get("source", "")
            params = request.get("params") or {}
            try:
                rows = getattr(self, source)(**params)
                items.extend(rows)
                sources.append(source)
            except Exception as exc:  # one dead source must not stop the rest
                errors.append({"source": source, "error": f"{type(exc).__name__}: {exc}"})
        seen, unique = set(), []
        for item in items:
            row = item.to_dict()
            if row["hash"] in seen:
                continue
            seen.add(row["hash"])
            unique.append(row)
        return {"items": unique, "errors": errors, "sources": sorted(set(sources)),
                "fetched_at": _iso(self.now())}

    def relevance(self, item: dict, instrument: str, category: str = "fx") -> dict:
        if (category or "").lower() == "synthetic":
            return {"score": 0, "applicable": False,
                    "reason": "synthetic index: macro/news do not explain its mechanism",
                    "matched": []}
        text = f"{item.get('title', '')} {item.get('summary', '')}".upper()
        matched = []
        for token in [instrument] + list(item.get("tags") or []):
            token = str(token).upper()
            if token and token in text:
                matched.append(token)
        base = instrument.split()[0].upper()
        if len(base) >= 3 and base[:3] in text:
            matched.append(base[:3])
        return {"score": float(len(set(matched))), "applicable": True, "matched": sorted(set(matched)),
                "reason": "" if matched else "no instrument match"}

    def market_context(self, collection: dict, instrument: str, category: str = "fx") -> dict:
        items = []
        for row in collection.get("items", []):
            rel = self.relevance(row, instrument, category)
            # Kept even when not applicable: the item stays visible with its
            # relevance flag, but a synthetic index never uses it as a factor.
            items.append({**row, "relevance": rel})
        items.sort(key=lambda i: (-i["relevance"]["score"], i.get("title", "")))
        synthetic = (category or "").lower() == "synthetic"
        return {
            "news": [i for i in items if "news" in (i.get("tags") or [])],
            "macro": [i for i in items if "macro" in (i.get("tags") or [])],
            "other": [i for i in items if not ({"news", "macro"} & set(i.get("tags") or []))],
            "not_applicable": synthetic,
            "use_as_factor": not synthetic,
            "reason": ("synthetic index: macro events do not describe its price mechanism"
                       if synthetic else ""),
            "errors": collection.get("errors", []),
        }
