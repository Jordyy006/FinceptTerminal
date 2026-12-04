"""Personal trading knowledge base (RAG over the journal).

No external LLM required: a simple TF-IDF-ish scorer over journal entries.
"""

from __future__ import annotations

import math
import re
from collections import Counter


def _tok(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


class KnowledgeBase:
    def __init__(self):
        self._docs: list[dict] = []

    def add(self, entry: dict):
        self._docs.append(entry)

    def query(self, q: str, top: int = 5) -> list[dict]:
        qt = _tok(q)
        if not qt:
            return []
        scored = []
        for d in self._docs:
            dt = _tok(" ".join(str(v) for v in d.values()))
            score = sum(dt.count(t) for t in qt) / (1 + len(dt))
            scored.append((score, d))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [d for s, d in scored[:top] if s > 0]