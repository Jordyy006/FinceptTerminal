"""ntfy notification integration (self-hosted or ntfy.sh)."""

from __future__ import annotations

import json
import sys
import urllib.request


def send(topic: str, message: str, title: str = "Fincept", server: str = "https://ntfy.sh") -> dict:
    url = f"{server.rstrip('/')}/{topic}"
    req = urllib.request.Request(url, data=message.encode("utf-8"),
                                 headers={"Title": title, "Content-Type": "text/plain"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "status": r.status}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def main(argv: list[str] | None = None) -> int:
    a = argv or sys.argv[1:]
    topic = a[0] if a else "fincept"
    msg = a[1] if len(a) > 1 else "test"
    print(json.dumps(send(topic, msg)))
    return 0


if __name__ == "__main__":
    sys.exit(main())