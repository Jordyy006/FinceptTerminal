"""Unified data provider manager.

Tracks API keys, quotas, freshness and fallback sources for every provider.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


@dataclass
class ProviderStatus:
    id: str
    name: str
    enabled: bool = True
    has_key: bool = False
    quota_used: int = 0
    quota_limit: int = 0
    last_update: str = ""
    stale: bool = False
    error: str = ""


class ProviderManager:
    def __init__(self):
        self._providers: dict[str, ProviderStatus] = {}
        self._fallbacks: dict[str, str] = {}

    def register(self, pid: str, name: str, quota: int = 0, fallback: str | None = None):
        self._providers[pid] = ProviderStatus(pid, name, quota_limit=quota)
        if fallback:
            self._fallbacks[pid] = fallback

    def set_key(self, pid: str, has_key: bool):
        if pid in self._providers:
            self._providers[pid].has_key = has_key

    def record_use(self, pid: str, n: int = 1):
        if pid in self._providers:
            self._providers[pid].quota_used += n

    def mark_update(self, pid: str, ts: str, stale: bool = False):
        if pid in self._providers:
            self._providers[pid].last_update = ts
            self._providers[pid].stale = stale

    def mark_error(self, pid: str, err: str):
        if pid in self._providers:
            self._providers[pid].error = err

    def get(self, pid: str) -> ProviderStatus | None:
        return self._providers.get(pid)

    def primary_with_fallback(self, pid: str) -> str:
        """Return the provider to use, falling back if primary is disabled/errored."""
        p = self._providers.get(pid)
        if p and p.enabled and not p.error:
            return pid
        fb = self._fallbacks.get(pid)
        if fb and fb in self._providers and self._providers[fb].enabled:
            return fb
        return pid

    def all_status(self) -> list[ProviderStatus]:
        return list(self._providers.values())