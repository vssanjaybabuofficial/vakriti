"""Per-purpose consent (DPDP): assist | portal_draft | wa_import | notify. The latest row per purpose wins."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.store.entities import Consent
from app.store.models import utcnow

PURPOSES = ("assist", "portal_draft", "wa_import", "notify")


def public_consent(c: Consent) -> dict[str, Any]:
    return {"id": c.id, "client_id": c.client_id, "purpose": c.purpose, "granted": c.granted,
            "language": c.language, "text_version": c.text_version, "granted_by": c.granted_by,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "withdrawn_at": c.withdrawn_at.isoformat() if c.withdrawn_at else None}


async def latest(repo: Any, client_id: str) -> dict[str, Consent]:
    async with repo.sessions() as s:
        rows = (await s.execute(select(Consent).where(Consent.client_id == client_id)
                                .order_by(Consent.created_at))).scalars().all()
    out: dict[str, Consent] = {}
    for r in rows:
        out[r.purpose] = r
    return out


async def has_consent(repo: Any, client_id: str | None, purpose: str) -> bool:
    if not client_id:
        return False
    c = (await latest(repo, client_id)).get(purpose)
    return bool(c and c.granted and c.withdrawn_at is None)


async def record(repo: Any, client_id: str, purpose: str, granted: bool, language: str, text_version: str,
                 by: str | None, actor: str) -> Consent:
    async with repo.sessions() as s:
        if not granted:  # withdrawing marks earlier grants as withdrawn
            for old in (await s.execute(select(Consent).where(Consent.client_id == client_id,
                                                              Consent.purpose == purpose,
                                                              Consent.withdrawn_at.is_(None)))).scalars():
                old.withdrawn_at = utcnow()
        row = Consent(client_id=client_id, purpose=purpose, granted=granted, language=language,
                      text_version=text_version, granted_by=by)
        s.add(row)
        await s.commit()
    await repo.append_subject("client", client_id, "consent_granted" if granted else "consent_withdrawn", actor,
                              {"purpose": purpose, "language": language, "text_version": text_version},
                              actor_user_id=by)
    return row
