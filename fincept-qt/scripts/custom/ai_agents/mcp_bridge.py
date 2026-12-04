"""OpenBB / FRED MCP bridge helper.

Fincept already has an MCP Servers screen; this module just formats requests
for an external MCP server (e.g. FRED) over stdio JSON-RPC.
"""

from __future__ import annotations

import json
import subprocess


def call(server_cmd: list[str], method: str, params: dict) -> dict:
    """Send a single JSON-RPC request to an MCP server over stdio."""
    req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    p = subprocess.run(server_cmd, input=json.dumps(req), capture_output=True, text=True, timeout=30)
    try:
        return json.loads(p.stdout)
    except Exception as exc:
        return {"error": str(exc), "stderr": p.stderr}