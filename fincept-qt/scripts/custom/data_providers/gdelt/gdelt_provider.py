"""GDELT global news intelligence (no API key).

Docs: https://blog.gdeltproject.org/gdelt-doc-2-0-api-decoder/
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request

ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"


def search(query: str, mode: str = "artlist", maxrecords: int = 50) -> dict:
    params = {"query": query, "mode": mode, "format": "json", "maxrecords": maxrecords}
    url = ENDPOINT + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as exc:
        return {"error": str(exc), "url": url}


def main(argv: list[str] | None = None) -> int:
    q = (argv or sys.argv[1:2] or ["central bank"])[0]
    print(json.dumps(search(q), default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())