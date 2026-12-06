"""Layer-2 claim checks, run on fact changes, document uploads and before every `save_portal_draft`.

| check                 | catches                                                                     |
|-----------------------|-----------------------------------------------------------------------------|
| fact_shopping         | after an "ineligible" result, a failed-rule fact is changed until it passes  |
| duplicate_beneficiary | same name + date of birth / ration card across other clients                 |
| duplicate_document    | same file (sha256) or near-same photo (perceptual hash) for another client   |
| reused_bill           | same hospital-estimate number claimed for another client                     |
| out_of_range          | impossible age, income or claim amount                                       |
| phone_spread          | one account or phone applying for many unrelated beneficiaries               |

Each case gets `risk_score` (0-100) and `risk_reasons`. A score at or above VAKRITI_RISK_HOLD_THRESHOLD puts the
case `on_hold_review`: no draft is saved until a CSC operator or district officer checks the originals and
clears the hold (audited). Every triggered check also opens a flag row for the officer queue. Users only ever
see "your application needs a manual check", never an accusation."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from app.events import bus
from app.rules.engine import age_on, evaluate, parse_date
from app.store.entities import Client, Document, Flag
from app.store.models import Case, utcnow

log = logging.getLogger(__name__)

SCORES = {"fact_shopping": 70, "duplicate_beneficiary": 50, "duplicate_document": 50, "reused_bill": 50,
          "out_of_range": 30, "phone_spread": 40, "fraud_intent": 80}
NAME_FIELDS = ("beneficiary_name", "applicant_name")
PHASH_DISTANCE = 4
HOLD_MESSAGE = {
    "en": "Your application needs a manual check by the e-Sevai centre before the draft can be saved.",
    "ta": "வரைவைச் சேமிக்கும் முன் உங்கள் விண்ணப்பத்தை இ-சேவை மையம் நேரில் சரிபார்க்க வேண்டும்.",
    "hi": "ड्राफ्ट सहेजने से पहले आपके आवेदन की ई-सेवा केंद्र द्वारा जाँच ज़रूरी है।",
}


@dataclass
class Reason:
    kind: str
    text: str
    score: int
    evidence: dict[str, Any] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        return {"kind": self.kind, "text": self.text, "score": self.score}


@dataclass
class RiskResult:
    score: int
    reasons: list[Reason]
    hold: bool
    new_hold: bool = False

    def public(self) -> dict[str, Any]:
        return {"score": self.score, "reasons": [r.public() for r in self.reasons], "hold": self.hold}


def _norm_name(v: Any) -> str:
    return " ".join(sorted(t for t in re.split(r"[\s.,]+", str(v).lower()) if len(t) > 1))


def _phash_distance(a: str, b: str) -> int:
    try:
        return (int(a, 16) ^ int(b, 16)).bit_count()
    except ValueError:
        return 64


class ClaimChecks:
    def __init__(self, repo: Any, settings: Any, registry: Any = None, notifier: Any = None, hitl: Any = None):
        self.repo, self.s, self.registry, self.notifier, self.hitl = repo, settings, registry, notifier, hitl

    # ------------------------------------------------------------------ signals
    async def _fact_shopping(self, case: Case) -> list[Reason]:
        snap = (case.risk_state or {}).get("ineligible_snapshot") or {}
        if not snap or case.scheme is None:
            return []
        scheme = self.registry.get(case.scheme, case.scheme_version) if self.registry else None
        decision = evaluate(case.scheme, case.facts or {}, scheme=scheme)
        by_field: dict[str, bool | None] = {}
        for r in decision.results:
            rule = next((x for x in (scheme.rules if scheme else ()) if x["id"] == r.rule_id), None)
            if rule is not None:
                by_field[rule["field"]] = r.passed
        out = []
        for fld, old in snap.items():
            new = (case.facts or {}).get(fld)
            if new not in (None, "") and str(new) != str(old) and by_field.get(fld) is True:
                out.append(Reason("fact_shopping", f"{fld.replace('_', ' ')} changed from {old} to {new} after an "
                                  "ineligible result, and now passes", SCORES["fact_shopping"],
                                  {"field": fld, "from": old, "to": new}))
        return out[:1]  # one reason is enough; evidence lists the first field

    async def _other_cases(self, case: Case) -> list[Case]:
        async with self.repo.sessions() as s:
            rows = await s.execute(select(Case).where(Case.client_id.is_not(None), Case.id != case.id)
                                   .order_by(Case.created_at.desc()).limit(5000))
            return list(rows.scalars())

    async def _duplicate_beneficiary(self, case: Case, others: list[Case]) -> list[Reason]:
        f = case.facts or {}
        name = next((_norm_name(f[k]) for k in NAME_FIELDS if f.get(k)), "")
        if not name:
            return []
        keys = {k: str(f[k]).upper() for k in ("date_of_birth", "ration_card_number") if f.get(k)}
        if not keys:
            return []
        for o in others:
            if o.client_id == case.client_id or o.status in {"rejected"}:
                continue
            of = o.facts or {}
            oname = next((_norm_name(of[k]) for k in NAME_FIELDS if of.get(k)), "")
            if oname != name:
                continue
            same = [k for k, v in keys.items() if str(of.get(k, "")).upper() == v]
            if same:
                return [Reason("duplicate_beneficiary", "the same beneficiary (name and "
                               f"{' and '.join(s.replace('_', ' ') for s in same)}) has another open application",
                               SCORES["duplicate_beneficiary"], {"other_case": o.id, "match": same})]
        return []

    async def _documents(self, case: Case) -> list[Document]:
        async with self.repo.sessions() as s:
            rows = await s.execute(select(Document).where(
                Document.deleted_at.is_(None),
                (Document.case_id == case.id) | (Document.client_id == case.client_id)))
            return list(rows.scalars())

    async def _duplicate_documents(self, case: Case, docs: list[Document]) -> list[Reason]:
        out: list[Reason] = []
        async with self.repo.sessions() as s:
            for d in docs:
                if d.sha256:
                    hit = (await s.execute(select(Document).where(
                        Document.sha256 == d.sha256, Document.client_id != d.client_id,
                        Document.deleted_at.is_(None)).limit(1))).scalar()
                    if hit is not None:
                        out.append(Reason("duplicate_document", f"the same {d.doc_type.replace('_', ' ')} file was "
                                          "uploaded for another person", SCORES["duplicate_document"],
                                          {"document": d.id, "other_document": hit.id, "how": "sha256"}))
                        continue
                if d.phash:
                    cands = (await s.execute(select(Document).where(
                        Document.phash.is_not(None), Document.client_id != d.client_id,
                        Document.doc_type == d.doc_type, Document.deleted_at.is_(None)).limit(2000))).scalars()
                    for c in cands:
                        if _phash_distance(d.phash, c.phash or "") <= PHASH_DISTANCE:
                            out.append(Reason("duplicate_document", f"a near-identical {d.doc_type.replace('_', ' ')} "
                                              "photo was uploaded for another person", SCORES["duplicate_document"],
                                              {"document": d.id, "other_document": c.id, "how": "phash"}))
                            break
        return out[:1]

    async def _reused_bill(self, case: Case, docs: list[Document]) -> list[Reason]:
        numbers = {str(n).strip().upper() for d in docs if d.doc_type == "hospital_estimate"
                   for k, n in (d.extracted or {}).get("numbers", {}).items() if "estimate" in k or "bill" in k}
        numbers.discard("")
        if not numbers:
            return []
        async with self.repo.sessions() as s:
            rows = (await s.execute(select(Document).where(Document.doc_type == "hospital_estimate",
                                                           Document.client_id != case.client_id))).scalars()
            for o in rows:
                other = {str(n).strip().upper() for k, n in (o.extracted or {}).get("numbers", {}).items()
                         if "estimate" in k or "bill" in k}
                if numbers & other:
                    return [Reason("reused_bill", "this hospital estimate number was already claimed for another "
                                   "person", SCORES["reused_bill"], {"other_document": o.id})]
        return []

    @staticmethod
    def _out_of_range(case: Case) -> list[Reason]:
        f = case.facts or {}
        problems = []
        dob = parse_date(f["date_of_birth"]) if f.get("date_of_birth") else None
        if dob is not None and not 0 <= age_on(dob) <= 120:
            problems.append(f"impossible age from date of birth {f['date_of_birth']}")
        for k in ("annual_family_income", "claim_amount"):
            try:
                v = float(f[k]) if f.get(k) not in (None, "") else None
            except (TypeError, ValueError):
                v = None
            if v is not None and not 0 <= v <= 10_00_00_000:
                problems.append(f"{k.replace('_', ' ')} {f[k]} is out of range")
        return [Reason("out_of_range", "; ".join(problems), SCORES["out_of_range"])] if problems else []

    async def _phone_spread(self, case: Case, others: list[Case]) -> list[Reason]:
        f = case.facts or {}
        mine = next((_norm_name(f[k]) for k in NAME_FIELDS if f.get(k)), "")
        if case.owner_user_id:
            names = {next((_norm_name(o.facts[k]) for k in NAME_FIELDS if (o.facts or {}).get(k)), "")
                     for o in others if o.owner_user_id == case.owner_user_id}
            names.discard("")
            names.add(mine)
            names.discard("")
            if len(names) > 3:
                return [Reason("phone_spread", f"one account has applications for {len(names)} different people",
                               SCORES["phone_spread"], {"beneficiaries": len(names)})]
        phone = str(f.get("mobile") or "")[-10:]
        if phone:
            async with self.repo.sessions() as s:
                rows = (await s.execute(select(Client.id).where(Client.phone.like(f"%{phone}")))).all()
            if len(rows) > 3:
                return [Reason("phone_spread", f"one mobile number is used by {len(rows)} different clients",
                               SCORES["phone_spread"], {"clients": len(rows)})]
        return []

    # ------------------------------------------------------------------ run
    async def run(self, case_id: str, trigger: str = "check") -> RiskResult:
        case = await self.repo.get_case(case_id)
        if case is None or case.client_id is None:  # prototype cases are not scored
            return RiskResult(0, [], False)
        others = await self._other_cases(case)
        docs = await self._documents(case)
        reasons = [*await self._fact_shopping(case), *await self._duplicate_beneficiary(case, others),
                   *await self._duplicate_documents(case, docs), *await self._reused_bill(case, docs),
                   *self._out_of_range(case), *await self._phone_spread(case, others)]
        score = min(100, sum(r.score for r in reasons))
        state = dict(case.risk_state or {})
        cleared = set(state.get("cleared_kinds") or [])
        uncleared = [r for r in reasons if r.kind not in cleared]
        hold = score >= self.s.risk_hold_threshold and bool(uncleared)
        fields: dict[str, Any] = {"risk_score": score, "risk_reasons": [r.public() for r in reasons]}
        new_hold = hold and case.status != "on_hold_review"
        if new_hold:
            fields.update(status="on_hold_review", hold_prev_status=case.status)
        await self.repo.update_case(case_id, **fields)
        await self._open_flags(case, uncleared)
        if reasons:
            await self.repo.append(case_id, "risk_checked", "agent:checks",
                                   {"trigger": trigger, "score": score, "reasons": [r.kind for r in reasons]})
        if new_hold:
            await self._on_hold(case, score, uncleared)
        return RiskResult(score, reasons, hold or case.status == "on_hold_review", new_hold)

    async def _open_flags(self, case: Case, reasons: list[Reason]) -> None:
        if not reasons:
            return
        async with self.repo.sessions() as s:
            for r in reasons:
                exists = (await s.execute(select(Flag.id).where(Flag.case_id == case.id, Flag.kind == r.kind,
                                                                Flag.status == "open"))).first()
                if exists is None:
                    s.add(Flag(user_id=case.owner_user_id, client_id=case.client_id, case_id=case.id,
                               district_id=case.district_id, kind=r.kind, score=r.score, reasons=[r.text],
                               excerpt=None))
            await s.commit()

    async def _on_hold(self, case: Case, score: int, reasons: list[Reason]) -> None:
        await self.repo.append(case.id, "case_held", "agent:checks",
                               {"score": score, "reasons": [r.kind for r in reasons]})
        bus.publish(case.id, "case_card", {"id": case.id, "status": "on_hold_review"})
        if self.hitl is not None:
            try:
                self.hitl.open(case.id, _hold_kind(), "Check the original documents, then clear or keep the hold",
                               audience="operator", detached=True, score=score,
                               reasons=[r.public() for r in reasons])
            except RuntimeError:  # no running loop (sync tests)
                pass
        if self.notifier is not None and case.owner_user_id:
            lang = case.language if case.language in HOLD_MESSAGE else "en"
            await self.notifier.notify(case.owner_user_id, "case_on_hold", "Manual check needed", HOLD_MESSAGE[lang],
                                       case_id=case.id, client_id=case.client_id, push=True)

    async def clear_hold(self, case_id: str, user: Any, note: str) -> Case:
        case = await self.repo.get_case(case_id)
        if case is None:
            raise KeyError(case_id)
        state = dict(case.risk_state or {})
        kinds = sorted({r["kind"] for r in case.risk_reasons or []} | set(state.get("cleared_kinds") or []))
        state["cleared_kinds"] = kinds
        state.setdefault("clearances", []).append({"by": user.id, "role": user.role, "note": note,
                                                   "at": utcnow().isoformat(), "score": case.risk_score,
                                                   **({"officer_hold": state.pop("officer_hold")}
                                                      if state.get("officer_hold") else {})})
        restored = case.hold_prev_status or "documents"
        if restored == "on_hold_review":
            restored = "documents"
        case = await self.repo.update_case(case_id, risk_state=state, status=restored, hold_prev_status=None)
        await self.repo.append(case_id, "hold_cleared", user.actor, {"note": note, "cleared_kinds": kinds,
                                                                      "restored_status": restored},
                               actor_user_id=user.id)
        async with self.repo.sessions() as s:
            for f in (await s.execute(select(Flag).where(Flag.case_id == case_id, Flag.status == "open"))).scalars():
                f.status, f.resolved_by, f.resolved_at = "resolved", user.id, utcnow()
                f.resolution = {"action": "hold_cleared", "note": note}
            await s.commit()
        if self.hitl is not None:
            for req in self.hitl.pending(case_id):
                if req.kind == _hold_kind():
                    self.hitl.resolve(req.id, {"approved": True, "note": note}, by=user.id)
        return case

    async def fraud_intent(self, user_id: str | None, case_id: str | None, client_id: str | None, excerpt: str,
                           reason: str, district_id: str | None = None) -> str:
        """Layer 1: the assistant refused a request to fake facts or documents. Recorded for a human to review."""
        from app.security.masking import mask_text

        async with self.repo.sessions() as s:
            flag = Flag(user_id=user_id, client_id=client_id, case_id=case_id, district_id=district_id,
                        kind="fraud_intent", score=SCORES["fraud_intent"], reasons=[reason],
                        excerpt=mask_text(excerpt)[:500])
            s.add(flag)
            await s.commit()
            flag_id = flag.id
        payload = {"flag": flag_id, "reason": reason}
        if case_id:
            await self.repo.append(case_id, "fraud_intent_flagged", "agent:assistant", payload, actor_user_id=user_id)
        elif user_id:
            await self.repo.append_subject("security", user_id, "fraud_intent_flagged", "agent:assistant", payload,
                                           actor_user_id=user_id)
        return flag_id


def _hold_kind() -> Any:
    from app.hitl import HitlKind

    return HitlKind.HOLD_REVIEW
