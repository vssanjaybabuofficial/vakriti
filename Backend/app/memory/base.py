"""Types shared by the memory backends (local SQL and Google Cloud)."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

_WORD = re.compile(r"[a-z0-9]+")
KEYWORD_BOOST = 0.05  # per shared token, added to cosine similarity


def tokens(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2}


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


@dataclass
class Fact:
    namespace: str
    key: str
    value: dict[str, Any]
    text: str = ""
    source: str = "agent"
    confidence: float = 1.0
    embedded: bool = False  # True once a vector for `key + text` is stored

    def public(self) -> dict[str, Any]:
        return {"namespace": self.namespace, "key": self.key, "value": self.value, "text": self.text,
                "source": self.source, "confidence": self.confidence}


@dataclass
class EpisodeRow:
    agent: str
    action: str
    outcome: str  # commit | escalate | human | denied
    summary: str
    case_id: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    trace_id: str = ""
    ts: datetime | None = None
    id: str = ""

    def public(self) -> dict[str, Any]:
        return {"case_id": self.case_id, "agent": self.agent, "action": self.action, "outcome": self.outcome,
                "summary": self.summary, "trace_id": self.trace_id, "ts": self.ts.isoformat() if self.ts else ""}


class SemanticBackend(Protocol):
    async def get(self, namespace: str, key: str) -> Fact | None: ...
    async def put(self, fact: Fact, vector: list[float] | None) -> None: ...
    async def search(self, query: str, qvec: list[float] | None, namespaces: list[str] | None,
                     k: int) -> list[tuple[float, Fact]]: ...


class EpisodicBackend(Protocol):
    async def add(self, ep: EpisodeRow) -> None: ...
    async def query(self, case_id: str | None, agent: str | None, action: str | None, outcome: str | None,
                    limit: int) -> list[EpisodeRow]: ...
    async def since(self, after: datetime | None, limit: int) -> list[EpisodeRow]: ...


class ProceduralBackend(Protocol):
    async def learn(self, skill: str, trigger: str, steps: dict[str, Any], success: bool) -> None: ...
    async def get(self, skill: str, trigger: str) -> dict[str, Any] | None: ...
    async def list(self, skill: str | None) -> list[dict[str, Any]]: ...


class LessonBackend(Protocol):
    async def add(self, fact: str, topic: str) -> None: ...
    async def search(self, query: str, k: int) -> list[tuple[float, Fact]]: ...


def keyword_scores(query: str, facts: list[Fact], qvecs: dict[str, list[float]] | None = None,
                   qvec: list[float] | None = None, floor: float = 0.0) -> list[tuple[float, Fact]]:
    """Score facts: keyword overlap alone, or cosine similarity (vectors keyed by namespace:key) plus a keyword
    boost. Without a keyword match, a vector hit must clear `floor`."""
    q = tokens(query)
    out = []
    for f in facts:
        overlap = len(q & tokens(f"{f.key} {f.text}"))
        if qvec is None:
            score = float(overlap)
        else:
            vec = (qvecs or {}).get(f"{f.namespace}:{f.key}")
            sim = cosine(qvec, vec) if vec else 0.0
            if not overlap and sim < floor:
                continue
            score = sim + KEYWORD_BOOST * overlap
        if score > 0:
            out.append((score, f))
    return out
