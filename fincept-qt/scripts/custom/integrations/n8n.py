"""n8n webhook integration."""

from __future__ import annotations

import json
import urllib.request


def trigger(webhook_url: str, payload: dict) -> dict:
    req = urllib.request.Request(webhook_url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "status": r.status}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}