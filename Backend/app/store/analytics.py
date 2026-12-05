"""Copy the audit log and episodic memory into BigQuery for district analytics.

The audit log stays in Cloud SQL (the hash chain needs transactions) and episodic memory in Firestore (or the
case database locally); BigQuery gets an append-only copy. Incremental: each run reads BigQuery's watermark
(highest audit seq, latest episode ts) and loads only newer rows, so a run is safe to repeat. Load jobs are free,
so Cloud Scheduler triggers this hourly through /tasks/export. Rows are already PII-masked at write time."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.memory.store import MemoryStore
from app.store.models import AuditEvent
from app.store.repo import Repo

log = logging.getLogger(__name__)
BATCH = 5000

AUDIT_SCHEMA = (("seq", "INT64"), ("case_id", "STRING"), ("ts", "TIMESTAMP"), ("kind", "STRING"),
                ("actor", "STRING"), ("payload", "STRING"), ("prev_hash", "STRING"), ("hash", "STRING"),
                ("note", "STRING"))
EPISODE_SCHEMA = (("episode_id", "STRING"), ("case_id", "STRING"), ("agent", "STRING"), ("action", "STRING"),
                  ("outcome", "STRING"), ("summary", "STRING"), ("detail", "STRING"), ("trace_id", "STRING"),
                  ("ts", "TIMESTAMP"))


def _json(v: Any) -> str:
    return json.dumps(v, sort_keys=True, default=str)  # payload/detail: query with JSON_VALUE()


def _ts(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


class BigQueryExporter:
    def __init__(self, repo: Repo, memory: MemoryStore, project: str, dataset: str, client: Any | None = None):
        self.repo, self.memory, self.project, self.dataset = repo, memory, project, dataset
        self._client = client

    def client(self) -> Any:
        if self._client is None:
            from google.cloud import bigquery

            self._client = bigquery.Client(project=self.project or None)
        return self._client

    def _table_id(self, name: str) -> str:
        return f"{self.client().project}.{self.dataset}.{name}"

    def _ensure(self, name: str, schema: tuple[tuple[str, str], ...], watermark_col: str) -> Any:
        from google.cloud import bigquery

        table = bigquery.Table(self._table_id(name), schema=[bigquery.SchemaField(c, t) for c, t in schema])
        table.time_partitioning = bigquery.TimePartitioning(field="ts")
        self.client().create_table(table, exists_ok=True)
        rows = list(self.client().query(f"SELECT MAX({watermark_col}) AS w FROM `{self._table_id(name)}`").result())
        return rows[0]["w"]

    def _load(self, name: str, schema: tuple[tuple[str, str], ...], rows: list[dict[str, Any]]) -> None:
        from google.cloud import bigquery

        cfg = bigquery.LoadJobConfig(write_disposition="WRITE_APPEND",
                                     schema=[bigquery.SchemaField(c, t) for c, t in schema])
        self.client().load_table_from_json(rows, self._table_id(name), job_config=cfg).result()

    async def _export_audit(self) -> int:
        watermark = int(await asyncio.to_thread(self._ensure, "audit_events", AUDIT_SCHEMA, "seq") or 0)
        total = 0
        while True:
            async with self.repo.sessions() as s:
                evs = list((await s.execute(select(AuditEvent).where(AuditEvent.seq > watermark)
                                            .order_by(AuditEvent.seq).limit(BATCH))).scalars())
            if not evs:
                return total
            rows = [{"seq": e.seq, "case_id": e.case_id, "ts": _ts(e.ts), "kind": e.kind, "actor": e.actor,
                     "payload": _json(e.payload), "prev_hash": e.prev_hash, "hash": e.hash, "note": e.note}
                    for e in evs]
            await asyncio.to_thread(self._load, "audit_events", AUDIT_SCHEMA, rows)
            watermark, total = evs[-1].seq, total + len(evs)

    async def _export_episodes(self) -> int:
        watermark = await asyncio.to_thread(self._ensure, "memory_episodic", EPISODE_SCHEMA, "ts")
        total = 0
        while True:
            eps = await self.memory.episodes_since(watermark, BATCH)
            if not eps:
                return total
            rows = [{"episode_id": e.id, "case_id": e.case_id, "agent": e.agent, "action": e.action,
                     "outcome": e.outcome, "summary": e.summary, "detail": _json(e.detail),
                     "trace_id": e.trace_id, "ts": _ts(e.ts)} for e in eps]
            await asyncio.to_thread(self._load, "memory_episodic", EPISODE_SCHEMA, rows)
            watermark, total = eps[-1].ts, total + len(eps)

    async def export(self) -> dict[str, int]:
        """Load rows newer than BigQuery's watermarks. Returns rows loaded per table."""
        loaded = {"audit_events": await self._export_audit(), "memory_episodic": await self._export_episodes()}
        log.info("bigquery export: %s", loaded)
        return loaded
