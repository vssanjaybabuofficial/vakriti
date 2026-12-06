"""Background job runner (M9): portal drafts, imports, policy extraction.

Modes (VAKRITI_WORKER_MODE):
  inline       - local default: jobs run as in-process asyncio tasks right after enqueue.
  manual       - jobs stay queued until POST /tasks/jobs (tests, or a separate local worker process).
  cloud_tasks  - each job becomes a Cloud Task that POSTs {"job_id"} to VAKRITI_WORKER_URL/tasks/jobs with an
                 OIDC token for VAKRITI_TASKS_SA. The worker is the same image deployed as its own Cloud Run
                 service, so Playwright runs never share the API's resources.
Jobs are rows in `jobs`, so a crash leaves a visible queued/failed job; claiming a job is compare-and-set."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select, update

from app.store.entities import Job
from app.store.models import utcnow

log = logging.getLogger(__name__)
Handler = Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]]
MAX_ATTEMPTS = 3


class Worker:
    def __init__(self, repo: Any, settings: Any, mode: str | None = None) -> None:
        self.repo, self.s = repo, settings
        self.mode = mode or settings.worker_mode_resolved()
        self.handlers: dict[str, Handler] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        # Runs before every job, e.g. reloading the scheme registry: on a separate worker service another process
        # may have published or rolled back a scheme version since this one started.
        self.before_job: Callable[[], Awaitable[Any]] | None = None

    def register(self, kind: str, handler: Handler) -> None:
        self.handlers[kind] = handler

    async def enqueue(self, kind: str, payload: dict[str, Any], dedupe_key: str | None = None) -> Job:
        async with self.repo.sessions() as s:
            if dedupe_key:
                existing = (await s.execute(select(Job).where(Job.dedupe_key == dedupe_key,
                                                              Job.status.in_(["queued", "running"])))).scalar()
                if existing is not None:
                    return existing
            job = Job(kind=kind, payload=payload, dedupe_key=dedupe_key)
            s.add(job)
            await s.commit()
        if self.mode == "inline":
            self._spawn(self.run(job.id))
        elif self.mode == "cloud_tasks":
            await self._cloud_task(job.id)
        return job

    def _spawn(self, coro: Awaitable[Any]) -> None:
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def drain(self, timeout: float = 30.0) -> None:
        """Wait for in-process jobs (tests and graceful shutdown)."""
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=timeout)

    async def get(self, job_id: str) -> Job | None:
        async with self.repo.sessions() as s:
            return await s.get(Job, job_id)

    async def run(self, job_id: str) -> Job | None:
        async with self.repo.sessions() as s:
            res = await s.execute(update(Job).where(Job.id == job_id, Job.status == "queued")
                                  .values(status="running", attempts=Job.attempts + 1, updated_at=utcnow()))
            await s.commit()
            if res.rowcount != 1:  # someone else claimed it, or it is finished
                return await s.get(Job, job_id)
            job = await s.get(Job, job_id)
        handler = self.handlers.get(job.kind)
        status, result, error = "failed", None, None
        if handler is None:
            error = f"no handler for {job.kind}"
        else:
            try:
                if self.before_job is not None:
                    await self.before_job()
                result = await handler(dict(job.payload or {})) or {}
                status = "done"
            except Exception as exc:
                log.exception("job %s (%s) failed", job_id, job.kind)
                error = f"{type(exc).__name__}: {exc}"
                status = "queued" if job.attempts < MAX_ATTEMPTS and getattr(exc, "retryable", False) else "failed"
        async with self.repo.sessions() as s:
            row = await s.get(Job, job_id)
            row.status, row.result, row.error, row.updated_at = status, _jsonable(result), error, utcnow()
            await s.commit()
        if status == "queued" and self.mode == "inline":
            await asyncio.sleep(min(30, 2 ** job.attempts))
            return await self.run(job_id)
        return row

    async def run_pending(self, limit: int = 10) -> list[str]:
        async with self.repo.sessions() as s:
            ids = [j for (j,) in (await s.execute(select(Job.id).where(Job.status == "queued")
                                                  .order_by(Job.created_at).limit(limit))).all()]
        for job_id in ids:
            await self.run(job_id)
        return ids

    async def _cloud_task(self, job_id: str) -> None:  # pragma: no cover - needs Cloud Tasks
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        s = self.s
        creds, project = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        parent = f"projects/{s.gcp_project or project}/locations/{s.tasks_location}/queues/{s.tasks_queue}"
        body = {"task": {"httpRequest": {
            "httpMethod": "POST", "url": f"{s.worker_url.rstrip('/')}/tasks/jobs",
            "headers": {"Content-Type": "application/json"},
            "body": base64.b64encode(json.dumps({"job_id": job_id}).encode()).decode(),
            "oidcToken": {"serviceAccountEmail": s.tasks_sa, "audience": s.worker_url}}}}
        r = await asyncio.to_thread(AuthorizedSession(creds).post,
                                    f"https://cloudtasks.googleapis.com/v2/{parent}/tasks", json=body, timeout=10)
        r.raise_for_status()


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str)) if value is not None else None
