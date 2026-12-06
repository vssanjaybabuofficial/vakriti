"""Dev / test hooks. Mounted only when PORTAL_ENV=local."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from .. import otp as otps
from ..lifecycle import clock_day, clock_offset, refresh_all
from ..models import ClockState
from ..state import CHAOS_MODES
from ..web import DB, State, api_error

router = APIRouter(prefix="/dev", tags=["dev"])


@router.post("/clock/advance")
async def clock_advance(db: DB, state: State, days: float = Query(7.0, ge=0, le=365)) -> dict[str, Any]:
    row = await db.get(ClockState, 1)
    if row is None:
        row = ClockState(id=1, offset_days=0.0)
        db.add(row)
    row.offset_days += days
    await db.commit()
    changes = await refresh_all(db, state)
    return {"offset_days": row.offset_days, "status_changes": changes}


@router.get("/clock")
async def clock_get(db: DB) -> dict[str, float]:
    return {"offset_days": await clock_offset(db), "day": await clock_day(db)}


@router.post("/chaos")
async def set_chaos(state: State, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    modes = set(body.get("modes") or [])
    unknown = modes - CHAOS_MODES
    if unknown:
        raise api_error(422, "unknown_mode", f"Unknown chaos modes: {sorted(unknown)}")
    rate = float(body.get("rate", 0.25))
    if not 0 <= rate <= 1:
        raise api_error(422, "bad_rate", "rate must be between 0 and 1")
    state.chaos.modes = modes
    state.chaos.rate = rate
    if body.get("seed") is not None:
        state.chaos.rng.seed(body["seed"])
    return {"modes": sorted(state.chaos.modes), "rate": state.chaos.rate}


@router.get("/chaos")
async def get_chaos(state: State) -> dict[str, Any]:
    return {"modes": sorted(state.chaos.modes), "rate": state.chaos.rate, "stats": state.chaos.stats}


@router.get("/otp-latest")
async def otp_latest(db: DB) -> dict[str, str | None]:
    return await otps.latest_dev_code(db)


@router.get("/stats")
async def stats(state: State) -> dict[str, Any]:
    return {**state.chaos.stats, "webhooks_delivered": state.webhooks.delivered,
            "webhooks_failed": state.webhooks.failed}
