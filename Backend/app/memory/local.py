"""Local memory backends over the case database (SQLite in dev and tests, any SQLAlchemy URL).

Semantic recall ranks in Python: cosine similarity over JSON-stored embeddings plus a keyword boost, or keyword
overlap alone when embeddings are off. Lessons live in the semantic table under the `lesson` namespace."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.memory.base import EpisodeRow, Fact, keyword_scores
from app.store.models import Episode, Procedure, SemanticFact, utcnow
from app.store.repo import Repo


class SqlSemantic:
    def __init__(self, repo: Repo) -> None:
        self.sessions = repo.sessions

    async def _row(self, s: Any, namespace: str, key: str) -> SemanticFact | None:
        return (await s.execute(select(SemanticFact).where(
            SemanticFact.namespace == namespace, SemanticFact.key == key))).scalar_one_or_none()

    @staticmethod
    def _fact(r: SemanticFact) -> Fact:
        return Fact(r.namespace, r.key, r.value, r.text, r.source, r.confidence, r.embedding is not None)

    async def get(self, namespace: str, key: str) -> Fact | None:
        async with self.sessions() as s:
            row = await self._row(s, namespace, key)
            return self._fact(row) if row else None

    async def put(self, fact: Fact, vector: list[float] | None) -> None:
        async with self.sessions() as s:
            row = await self._row(s, fact.namespace, fact.key)
            if row is None:
                row = SemanticFact(namespace=fact.namespace, key=fact.key)
                s.add(row)
            row.value, row.text, row.source, row.confidence = fact.value, fact.text, fact.source, fact.confidence
            if vector is not None or not fact.embedded:
                row.embedding = vector
            row.updated_at = utcnow()
            await s.commit()

    async def search(self, query: str, qvec: list[float] | None, namespaces: list[str] | None,
                     k: int) -> list[tuple[float, Fact]]:
        stmt = select(SemanticFact)
        if namespaces:
            stmt = stmt.where(SemanticFact.namespace.in_(namespaces))
        async with self.sessions() as s:
            rows = list((await s.execute(stmt)).scalars())
        vecs = {f"{r.namespace}:{r.key}": r.embedding for r in rows if r.embedding}
        return keyword_scores(query, [self._fact(r) for r in rows], vecs, qvec, get_settings().memory_min_similarity)


class SqlEpisodic:
    def __init__(self, repo: Repo) -> None:
        self.sessions = repo.sessions

    @staticmethod
    def _row(e: Episode) -> EpisodeRow:
        return EpisodeRow(e.agent, e.action, e.outcome, e.summary, e.case_id, e.detail, e.trace_id, e.ts, str(e.id))

    async def add(self, ep: EpisodeRow) -> None:
        async with self.sessions() as s:
            s.add(Episode(case_id=ep.case_id, agent=ep.agent, action=ep.action, outcome=ep.outcome,
                          summary=ep.summary, detail=ep.detail, trace_id=ep.trace_id, ts=ep.ts or utcnow()))
            await s.commit()

    async def query(self, case_id: str | None, agent: str | None, action: str | None, outcome: str | None,
                    limit: int) -> list[EpisodeRow]:
        stmt = select(Episode).order_by(Episode.id.desc()).limit(limit)
        for col, val in ((Episode.case_id, case_id), (Episode.agent, agent), (Episode.action, action),
                         (Episode.outcome, outcome)):
            if val is not None:
                stmt = stmt.where(col == val)
        async with self.sessions() as s:
            return [self._row(e) for e in (await s.execute(stmt)).scalars()]

    async def since(self, after: datetime | None, limit: int) -> list[EpisodeRow]:
        stmt = select(Episode).order_by(Episode.ts, Episode.id).limit(limit)
        if after is not None:
            stmt = stmt.where(Episode.ts > after)
        async with self.sessions() as s:
            return [self._row(e) for e in (await s.execute(stmt)).scalars()]


class SqlProcedural:
    def __init__(self, repo: Repo) -> None:
        self.sessions = repo.sessions

    async def _row(self, s: Any, skill: str, trigger: str) -> Procedure | None:
        return (await s.execute(select(Procedure).where(
            Procedure.skill == skill, Procedure.trigger == trigger))).scalar_one_or_none()

    async def learn(self, skill: str, trigger: str, steps: dict[str, Any], success: bool) -> None:
        async with self.sessions() as s:
            row = await self._row(s, skill, trigger)
            if row is None:
                row = Procedure(skill=skill, trigger=trigger, steps=steps, successes=0, failures=0)
                s.add(row)
            row.steps, row.successes, row.failures = apply_outcome(row.steps, row.successes, row.failures,
                                                                   steps, success)
            row.updated_at = utcnow()
            await s.commit()

    async def get(self, skill: str, trigger: str) -> dict[str, Any] | None:
        async with self.sessions() as s:
            row = await self._row(s, skill, trigger)
        return {"steps": row.steps, "successes": row.successes, "failures": row.failures} if row else None

    async def list(self, skill: str | None) -> list[dict[str, Any]]:
        stmt = select(Procedure).order_by(Procedure.skill, Procedure.trigger)
        if skill:
            stmt = stmt.where(Procedure.skill == skill)
        async with self.sessions() as s:
            rows = list((await s.execute(stmt)).scalars())
        return [{"skill": p.skill, "trigger": p.trigger, "steps": p.steps, "successes": p.successes,
                 "failures": p.failures} for p in rows]


def apply_outcome(cur_steps: dict[str, Any], successes: int, failures: int, steps: dict[str, Any],
                  success: bool) -> tuple[dict[str, Any], int, int]:
    """A new way that works replaces the old one and restarts its track record; failures count only against
    the steps that are currently stored."""
    if success:
        if cur_steps != steps:
            cur_steps, successes, failures = steps, 0, 0
        successes += 1
    elif cur_steps == steps:
        failures += 1
    return cur_steps, successes, failures
