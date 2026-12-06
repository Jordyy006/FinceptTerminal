"""Global intelligence hub: connectors, cache, dedup, provenance, relevance."""

import json
import os
import sys

from _harness import run

from intel_hub import IntelHub

FRED_JSON = json.dumps({"observations": [
    {"date": "2026-01-02", "value": "4.25"}, {"date": "2026-01-01", "value": "."}]})
WB_JSON = json.dumps([
    {"page": 1},
    [{"date": "2025", "value": 1234.5,
      "indicator": {"value": "GDP"},
      "country": {"value": "Senegal"}}]])
RSS_XML = """<?xml version="1.0"?>
<rss><channel>
  <item><title>BCEAO lowers rate</title><description>Monetary policy</description>
        <pubDate>Fri, 05 Dec 2026 10:00:00 GMT</pubDate><link>https://example.org/a</link></item>
  <item><title>Inflation note</title><description>Prices</description>
        <pubDate>Thu, 04 Dec 2026 10:00:00 GMT</pubDate><link>https://example.org/b</link></item>
</channel></rss>"""
ECB_CSV = "KEY,TIME_PERIOD,OBS_VALUE,TITLE\nEXR,2026-01,EUR rate\n"
IMF_JSON = json.dumps({"CompactData": {"DataSet": {"Series": {
    "@INDICATOR": "NGDP_R", "Obs": [{"@TIME_PERIOD": "2025", "@OBS_VALUE": "42.0"}]}}}})


class Http:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        for key, value in self.routes.items():
            if key in url:
                return value
        raise RuntimeError("unreachable " + url)


def hub(routes=None):
    return IntelHub(http_get=Http(routes or {}))


def test_fred_parses_and_caches():
    http = Http({"api.stlouisfed.org": FRED_JSON})
    h = IntelHub(http_get=http)
    items = h.fred("DGS10", api_key="free-key")
    assert len(items) == 1  # "." is skipped
    assert items[0].source == "FRED"
    assert items[0].summary == "value=4.25"
    assert items[0].url.endswith("DGS10")
    h.fred("DGS10", api_key="free-key")
    assert len(http.calls) == 1  # served from the cache


def test_fred_requires_a_key():
    saved = os.environ.pop("FRED_API_KEY", None)
    try:
        raised = False
        try:
            hub().fred("DGS10")
        except ValueError:
            raised = True
        assert raised
    finally:
        if saved is not None:
            os.environ["FRED_API_KEY"] = saved


def test_world_bank_parses():
    items = hub({"api.worldbank.org": WB_JSON}).world_bank("SN", "NY.GDP.MKTP.CD")
    assert len(items) == 1
    assert "Senegal" in items[0].summary
    assert items[0].timestamp == "2025"


def test_rss_parses_official_feed():
    http = Http({"example.org": RSS_XML})
    h = IntelHub(http_get=http)
    items = h.rss("https://example.org/rss", source="BCEAO", tags=["africa"])
    assert [i.title for i in items] == ["BCEAO lowers rate", "Inflation note"]
    assert items[0].url == "https://example.org/a"
    assert items[0].timestamp.startswith("Fri, 05 Dec")
    assert items[0].tags == ["africa"]


def test_ecb_csv_parses():
    items = hub({"data-api.ecb.europa.eu": ECB_CSV}).ecb("EXR", "USD.EUR.SP00.A")
    assert len(items) == 1
    assert items[0].summary == "value=EUR rate"


def test_imf_parses():
    items = hub({"dataservices.imf.org": IMF_JSON}).imf("IFS", "NGDP_R")
    assert len(items) == 1
    assert items[0].title == "NGDP_R 2025"
    assert items[0].summary == "value=42.0"


def test_collect_isolates_errors_and_dedupes():
    routes = {"api.stlouisfed.org": FRED_JSON, "example.org": RSS_XML}
    h = IntelHub(http_get=Http(routes))
    result = h.collect([
        {"source": "fred", "params": {"series_id": "DGS10", "api_key": "k"}},
        {"source": "rss", "params": {"url": "https://example.org/rss", "source": "BCEAO"}},
        {"source": "rss", "params": {"url": "https://example.org/rss", "source": "BCEAO"}},
        {"source": "rss", "params": {"url": "https://broken.example", "source": "X"}},
    ])
    assert result["errors"] and result["errors"][0]["source"] == "rss"
    hashes = [i["hash"] for i in result["items"]]
    assert len(hashes) == len(set(hashes))  # duplicated feed collapsed
    assert len(result["items"]) == 3  # 1 FRED + 2 RSS
    assert result["sources"] == ["fred", "rss"]


def test_provenance_fields():
    row = hub({"api.worldbank.org": WB_JSON}).world_bank("SN", "X")[0].to_dict()
    for key in ("source", "title", "summary", "timestamp", "url", "fetched_at", "hash"):
        assert key in row
    assert row["fetched_at"].endswith("Z")


def test_relevance_and_synthetic_rule():
    h = hub()
    item = {"title": "EUR inflation rises", "summary": "Euro area CPI", "tags": ["macro"]}
    fx = h.relevance(item, "EURUSD", "fx")
    assert fx["applicable"] is True and fx["score"] > 0
    synthetic = h.relevance(item, "Volatility 75 Index", "synthetic")
    assert synthetic["applicable"] is False and synthetic["score"] == 0

    collection = {"items": [dict(item, hash="1", source="ECB", timestamp="2026-01-01")],
                  "errors": []}
    context = h.market_context(collection, "Volatility 75 Index", "synthetic")
    assert context["not_applicable"] is True
    assert context["use_as_factor"] is False
    assert context["macro"]


if __name__ == "__main__":
    sys.exit(run(globals()))
