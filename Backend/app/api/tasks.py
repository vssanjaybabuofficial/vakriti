"""Scheduled / queued work: Cloud Scheduler and Cloud Tasks push here with an OIDC token; locally an
`X-Dev-Task: <tasks-dev-token>` header is accepted instead (VAKRITI_AUTH_MODE=none leaves them open)."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.auth.deps import require_task_auth
from app.config import get_settings
from app.core import core

router = APIRouter(tags=["tasks"], dependencies=[Depends(require_task_auth)])


@router.post("/tasks/track")
async def track_task() -> dict[str, Any]:
    """Prototype tracker (submitted prototype cases) + 2.0 portal polling (fallback when a webhook was missed)."""
    results = await core.tracker.run_due() if core.tracker is not None else []
    polled = await core.portal_sync.poll() if core.portal_sync is not None else []
    return {"results": results, "polled": polled}


@router.post("/tasks/export")
async def export_task() -> dict[str, Any]:
    """Copy new audit + episodic rows to BigQuery."""
    s = get_settings()
    if not s.analytics_dataset:
        return {"skipped": "VAKRITI_ANALYTICS_DATASET is not set"}
    from app.store.analytics import BigQueryExporter

    return {"loaded": await BigQueryExporter(core.repo, core.memory, s.gcp_project, s.analytics_dataset).export()}


@router.post("/tasks/retention")
async def retention_task() -> dict[str, Any]:
    """Delete documents past their retention date (default 365 days) and WhatsApp export ZIPs + media past
    theirs (default 7 days; the reviewed items stay for the audit)."""
    imports = await core.imports.retention_sweep() if core.imports is not None else 0
    return {"documents_deleted": await core.documents.retention_sweep(), "wa_imports_purged": imports}


@router.post("/tasks/abuse-scan")
async def abuse_scan_task() -> dict[str, Any]:
    """Layer-3 abuse signals over every recently active account and CSC centre (Cloud Scheduler, hourly)."""
    if core.abuse is None:
        return {"skipped": "abuse signals are not configured"}
    return await core.abuse.scan()


def _budget_payload(body: Any) -> dict[str, Any]:
    """Cloud Billing budget notification, as pushed by Pub/Sub ({"message": {"data": base64 JSON}}), or the
    bare JSON (local testing)."""
    import base64

    if not isinstance(body, dict):
        return {}
    msg = body.get("message")
    if isinstance(msg, dict) and msg.get("data"):
        try:
            return dict(json.loads(base64.b64decode(msg["data"]).decode()))
        except (ValueError, TypeError):
            return {}
    return body


@router.post("/tasks/budget-alert")
async def budget_alert_task(request: Request) -> dict[str, Any]:
    """Budget kill switch: when the actual spend crosses VAKRITI_BUDGET_KILL_THRESHOLD of the budget, live voice
    is paused in this process (runtime state; chat keeps working). A platform admin lifts it with
    POST /api/admin/kill-switch {on:false}; VAKRITI_KILL_SWITCH=true (infra/kill_switch.sh) pauses every instance."""
    from app.runtime import state

    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    data = _budget_payload(body)
    s = get_settings()

    def num(key: str) -> float:
        try:
            return float(data.get(key) or 0)
        except (TypeError, ValueError):
            return 0.0

    cost, budget, exceeded = num("costAmount"), num("budgetAmount"), num("alertThresholdExceeded")
    ratio = cost / budget if budget > 0 else exceeded
    trip = exceeded >= s.budget_kill_threshold or (budget > 0 and ratio >= s.budget_kill_threshold)
    state.last_budget_alert = {"cost": cost, "budget": budget, "threshold_exceeded": exceeded,
                               "currency": data.get("currencyCode"), "budget_name": data.get("budgetDisplayName")}
    if trip and not state.kill_switch:
        state.set_kill_switch(True, f"budget alert: {cost:g} of {budget:g} {data.get('currencyCode') or ''}".strip())
        await core.repo.append_subject("security", "kill-switch", "kill_switch_on", "system",
                                       {"source": "budget_alert", **state.last_budget_alert})
    return {"kill_switch": state.kill_switch, "tripped": trip, **state.last_budget_alert}


@router.post("/tasks/jobs")
async def jobs_task(request: Request) -> dict[str, Any]:
    """Cloud Tasks target: body {job_id} runs that job; an empty body runs queued jobs (manual worker mode)."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    job_id = (body or {}).get("job_id") if isinstance(body, dict) else None
    if job_id:
        job = await core.worker.run(str(job_id))
        return {"ran": [job.id] if job else [], "status": job.status if job else None}
    return {"ran": await core.worker.run_pending()}
