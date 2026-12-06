"""Documents (M7): stored per client so they can be reused across cases.

Upload -> type sniff -> quality check (Gemini vision, or a deterministic offline check with VAKRITI_FAKE_LLM)
-> PDF under the scheme's max_kb -> vault -> `documents` row with sha256 + perceptual hash -> claim checks."""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import timedelta
from typing import Any

from PIL import Image
from sqlalchemy import select

from app.agents import documents as doc_agent
from app.config import Settings
from app.docs.compress import PdfTooLarge, UnsupportedDocument, prepare_upload, sniff_mime
from app.events import bus
from app.harness.loop import Level, run_step
from app.ids import new_id
from app.security.masking import mask_aadhaar_deep, mask_value
from app.store.entities import Document
from app.store.models import utcnow

log = logging.getLogger(__name__)
PREPARE_TIMEOUT_S = 20.0


def public_document(d: Document) -> dict[str, Any]:
    return {"id": d.id, "doc_type": d.doc_type, "status": d.status, "issues": list(d.issues or []),
            "holder_name": d.holder_name, "bytes": d.bytes, "pages": d.pages, "mime": d.mime,
            "case_id": d.case_id, "client_id": d.client_id, "created_at": d.created_at.isoformat()
            if d.created_at else None}


def _masked_numbers(numbers: dict[str, Any]) -> dict[str, Any]:
    """Numbers read off a document, as stored: Aadhaar (by key or Verhoeff-valid value) and phones masked."""
    out: dict[str, Any] = {}
    for k, v in (numbers or {}).items():
        out[k] = mask_value(k, v) if str(k).lower() in {"aadhaar", "aadhaar_number", "phone", "mobile", "otp"} \
            else mask_aadhaar_deep({k: v})[k]
    return out


class DocumentService:
    def __init__(self, repo: Any, vault: Any, settings: Settings, checks: Any = None):
        self.repo, self.vault, self.s, self.checks = repo, vault, settings, checks

    async def _inspect(self, case: Any, data: bytes, mime: str, expected: str | None) -> tuple[str, Any, list[str]]:
        """(status, inspection|None, issues)."""
        if self.s.fake_llm:
            return self._fake_inspect(case, data, mime, expected)
        holder: dict[str, Any] = {}

        async def act(attempt: int, feedback: list[str]) -> doc_agent.DocInspection:
            holder["doc"] = await doc_agent.inspect(data, mime, expected, feedback)
            return holder["doc"]

        outcome = await run_step("verify_documents", case.id, act, doc_agent.verify_inspection,
                                 self.s.max_harness_retries, agent="agent:documents")
        doc = holder.get("doc")
        if doc is None:
            return "check_unavailable", None, list(dict.fromkeys(outcome.reasons))
        status = ("verified" if outcome.level == Level.COMMIT
                  else "needs_retake" if outcome.level == Level.L3_HUMAN else "unreadable")
        return status, doc, list(dict.fromkeys(outcome.reasons))

    @staticmethod
    def _fake_inspect(case: Any, data: bytes, mime: str, expected: str | None) -> tuple[str, Any, list[str]]:
        """Offline check: readable images of a reasonable size are accepted; tiny images need a retake."""
        facts = (case.facts or {}) if case is not None else {}
        name = facts.get("beneficiary_name") or facts.get("applicant_name") or ""
        insp = doc_agent.DocInspection(doc_type=expected or "other", holder_name=str(name), confidence=0.9,
                                       notes="offline check (VAKRITI_FAKE_LLM)")
        if mime.startswith("image/"):
            try:
                w, h = Image.open(io.BytesIO(data)).size
            except Exception:  # noqa: BLE001
                return "unreadable", insp, ["the photo could not be read"]
            if min(w, h) < 100:
                insp.blurry = True
                return "needs_retake", insp, ["photo is too small or blurry; please retake"]
        return "verified", insp, []

    async def add(self, case: Any, data: bytes, declared_mime: str | None, doc_type: str | None, source: str,
                  user_id: str | None, max_kb: int | None = None) -> dict[str, Any]:
        if case.client_id is None:
            raise ValueError("2.0 documents belong to a client; prototype cases use the supervisor")
        mime = sniff_mime(data, declared_mime)
        doc_id = new_id()
        max_bytes = (max_kb or self.s.doc_max_kb) * 1024
        try:  # CPU-heavy (PDF rasterising): off the event loop, with a deadline
            prepared = await asyncio.wait_for(
                asyncio.to_thread(prepare_upload, data, mime, max_bytes, title=f"{doc_type or 'document'}"),
                PREPARE_TIMEOUT_S)
        except (UnsupportedDocument, PdfTooLarge) as exc:
            raise ValueError(str(exc)) from exc
        except TimeoutError as exc:
            raise ValueError("the file took too long to process; upload a smaller or simpler file") from exc
        status, insp, issues = await self._inspect(case, data, mime, doc_type)
        final_type = (insp.doc_type if insp is not None and insp.doc_type and insp.doc_type != "other"
                      else doc_type) or "other"
        uri = self.vault.put(f"clients/{case.client_id}/{doc_id}.pdf", prepared.pdf, "application/pdf")
        row = Document(id=doc_id, client_id=case.client_id, case_id=case.id, doc_type=final_type, status=status,
                       mime="application/pdf", original_mime=mime, bytes=len(prepared.pdf),
                       original_bytes=prepared.original_bytes, pages=prepared.pages, sha256=prepared.sha256,
                       phash=prepared.phash, uri=uri, holder_name=(insp.holder_name if insp else None) or None,
                       extracted={"numbers": _masked_numbers(insp.numbers) if insp else {},
                                  "other_names": list(insp.other_names) if insp else [],
                                  "method": prepared.method},
                       issues=issues, source=source, uploaded_by=user_id,
                       retention_until=utcnow() + timedelta(days=self.s.retention_docs_days))
        async with self.repo.sessions() as s:
            s.add(row)
            await s.commit()
        await self.repo.append(case.id, "document_checked", "agent:documents",
                               {"document": doc_id, "doc_type": final_type, "status": status, "bytes": row.bytes,
                                "method": prepared.method}, actor_user_id=user_id)
        bus.publish(case.id, "tool_call", {"name": "verify_documents", "status": "done" if status == "verified"
                                           else "human", "reason": f"{final_type} {status}"})
        if self.checks is not None:
            await self.checks.run(case.id, trigger="document")
        return public_document(row)

    async def for_case(self, case: Any) -> list[Document]:
        """Documents attached to this case plus the client's reusable documents."""
        async with self.repo.sessions() as s:
            q = select(Document).where(Document.deleted_at.is_(None))
            q = q.where((Document.case_id == case.id) | (Document.client_id == case.client_id)) \
                if case.client_id else q.where(Document.case_id == case.id)
            rows = (await s.execute(q.order_by(Document.created_at))).scalars().all()
        latest: dict[str, Document] = {}
        for d in rows:  # newest upload of each type wins (a retake replaces the old one)
            latest[d.doc_type] = d
        return list(latest.values())

    async def for_client(self, client_id: str) -> list[Document]:
        async with self.repo.sessions() as s:
            rows = await s.execute(select(Document).where(Document.client_id == client_id,
                                                          Document.deleted_at.is_(None))
                                   .order_by(Document.created_at.desc()))
            return list(rows.scalars())

    async def get(self, doc_id: str) -> Document | None:
        async with self.repo.sessions() as s:
            return await s.get(Document, doc_id)

    def read(self, doc: Document) -> bytes:
        if not doc.uri:
            raise FileNotFoundError(doc.id)
        return self.vault.get(doc.uri)

    async def delete(self, doc: Document, reason: str) -> None:
        if doc.uri:
            try:
                self.vault.delete(doc.uri)
            except Exception:
                log.exception("could not delete %s", doc.id)
        async with self.repo.sessions() as s:
            row = await s.get(Document, doc.id)
            if row is not None:
                row.deleted_at, row.uri = utcnow(), None
                await s.commit()
        if doc.case_id:
            await self.repo.append(doc.case_id, "document_deleted", "system", {"document": doc.id, "reason": reason})

    async def retention_sweep(self) -> int:
        """Delete files past `retention_until` (scheduled through /tasks/retention)."""
        async with self.repo.sessions() as s:
            rows = (await s.execute(select(Document).where(Document.deleted_at.is_(None),
                                                           Document.retention_until.is_not(None),
                                                           Document.retention_until <= utcnow()))).scalars().all()
        for d in rows:
            await self.delete(d, "retention")
        return len(rows)
