"""2.0 cases: created for a client, pinned to a scheme version, facts validated against the scheme's fields,
eligibility from the rule engine only, and the contract case card."""
from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import select

from app.agents.supervisor import CaseStatus, can_transition
from app.events import bus
from app.rules.districts import district_synonyms
from app.rules.engine import Outcome, Scheme, evaluate, parse_date
from app.store.entities import Client, District, FactSource, PortalDraft
from app.store.models import Case

log = logging.getLogger(__name__)
_DIGITS = re.compile(r"\d")


def parse_amount(text: Any) -> int | None:
    """'1.2 lakh' / '1,20,000' / '90 thousand' / '₹90,000' / 90000 -> int rupees."""
    if isinstance(text, bool):
        return None
    if isinstance(text, int | float):
        return int(text)
    s = str(text).lower().replace(",", "").replace("₹", " ").replace("rs.", " ").replace("rs", " ").strip()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(lakhs?|lacs?|latcham|லட்சம்|लाख|thousand|k\b|aayiram|ஆயிரம்|हज़ार|हजार|"
                  r"crores?|करोड़)?", s)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2) or ""
    if unit.startswith(("lakh", "lac", "latcham", "லட்சம்", "लाख")):
        n *= 100000
    elif unit in {"thousand", "k", "aayiram", "ஆயிரம்", "हज़ार", "हजार"}:
        n *= 1000
    elif unit.startswith(("crore", "करोड़")):
        n *= 10000000
    return int(round(n))


def _match_option(value: str, options: list[str], synonyms: dict[str, str] | None = None) -> str | None:
    v = " ".join(str(value).lower().split())
    for o in options:
        if v == o.lower():
            return o
    for key, target in (synonyms or {}).items():
        if key.lower() in v and target in options:
            return target
    for o in options:  # "riverside" -> "Riverside General Hospital"; "chennai district" -> "Chennai"
        first = o.lower().split()[0]
        if len(first) > 3 and first in v.split():
            return o
    for o in options:
        if o.lower() in v:
            return o
    return None


YES = {"yes", "y", "haan", "ha", "ஆம்", "ஆமாம்", "हाँ", "हां", "true", "receiving", "already"}
NO = {"no", "n", "nahi", "nahin", "illai", "இல்லை", "நோ", "नहीं", "false", "none", "not"}


def normalize(scheme: Scheme, key: str, value: Any) -> tuple[Any, str | None]:
    """Validate and normalise one fact for a scheme field: (value, problem)."""
    f = scheme.get_field(key)
    if f is None:
        return None, f"{key} is not a field of {scheme.code}"
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, f"{key} is empty"
    kind = f.get("type", "string")
    raw = str(value).strip()
    if kind == "number":
        n = parse_amount(value)
        return (n, None) if n is not None and n >= 0 else (None, f"{key} must be a number")
    if kind == "date":
        d = parse_date(raw)
        return (d.isoformat(), None) if d else (None, f"{key} must be a date like 1958-04-12")
    if kind == "phone":
        digits = "".join(_DIGITS.findall(raw))[-10:]
        return (digits, None) if len(digits) == 10 and digits[0] in "6789" else (None, f"{key} needs 10 digits")
    if kind == "enum":
        synonyms = (scheme.intake_hints.get("synonyms") or {}).get(key) or {}
        if f.get("list") == "districts":  # "Trichy", "சென்னை", "चेन्नई" -> the canonical district
            synonyms = {**district_synonyms(), **synonyms}
        if f.get("list"):
            options = list(scheme.lists.get(f["list"], []))
        elif f.get("map"):
            options = list(scheme.maps.get(f["map"], {}).keys())
        else:
            options = list(f.get("options") or [])
        if set(options) == {"yes", "no"}:
            words = set(re.findall(r"[\w஀-௿ऀ-ॿ]+", raw.lower()))
            if words & NO:
                return "no", None
            if words & YES:
                return "yes", None
            return None, f"{key} must be yes or no"
        hit = _match_option(raw, options, synonyms)
        return (hit, None) if hit else (None, f"{key} must be one of: {', '.join(options)}")
    if f.get("pattern"):
        compact = re.sub(r"[\s-]", "", raw).upper()
        return (compact, None) if re.match(f["pattern"], compact) else (None, f"{key} looks wrong: {raw}")
    return raw[:200], None


class CaseService:
    def __init__(self, repo: Any, registry: Any, settings: Any, checks: Any = None, documents: Any = None):
        self.repo, self.registry, self.s, self.checks, self.documents = repo, registry, settings, checks, documents

    def scheme_of(self, case: Case) -> Scheme | None:
        if not case.scheme:
            return None
        try:
            return self.registry.get(case.scheme, case.scheme_version)
        except KeyError:
            return None

    async def client(self, client_id: str | None) -> Client | None:
        if not client_id:
            return None
        async with self.repo.sessions() as s:
            return await s.get(Client, client_id)

    async def defaults(self, scheme: Scheme, client: Client | None) -> dict[str, Any]:
        out: dict[str, Any] = {f["key"]: f["default"] for f in scheme.fields if "default" in f}
        if client is not None:
            if client.phone and scheme.get_field("mobile"):
                digits = "".join(_DIGITS.findall(client.phone))[-10:]
                if len(digits) == 10:
                    out["mobile"] = digits
            if client.district_id and scheme.get_field("district"):
                async with self.repo.sessions() as s:
                    d = await s.get(District, client.district_id)
                if d is not None:
                    out["district"] = d.name
        return out

    async def create(self, user: Any, client: Client, scheme_code: str | None, channel: str) -> Case:
        scheme = self.registry.active(scheme_code) if scheme_code else None
        csc_id = user.csc_id if user.role == "csc_operator" else (client.csc_id or "APP")
        district_id = client.district_id or user.district_id
        if district_id is None and user.role == "csc_operator":
            district_id = user.district_id
        case = await self.repo.create_case(csc_id=csc_id, client_id=client.id, owner_user_id=client.owner_user_id,
                                           district_id=district_id, channel=channel,
                                           scheme=scheme.code if scheme else None,
                                           scheme_version=scheme.version if scheme else None,
                                           language=client.language, status=CaseStatus.INTAKE.value)
        if scheme is not None:
            facts = await self.defaults(scheme, client)
            if facts:
                case = await self.repo.update_case(case.id, facts=facts)
        return case

    async def set_scheme(self, case_id: str, code: str) -> Case:
        scheme = self.registry.active(code)
        case = await self.repo.get_case(case_id)
        assert case is not None
        facts = {**await self.defaults(scheme, await self.client(case.client_id)), **(case.facts or {})}
        case = await self.repo.update_case(case_id, scheme=scheme.code, scheme_version=scheme.version, facts=facts,
                                           decision=None)
        await self.repo.append(case_id, "scheme_selected", "agent:assistant", {"scheme": scheme.code,
                                                                                 "version": scheme.version})
        return case

    async def set_status(self, case_id: str, status: str, force: bool = False) -> Case:
        case = await self.repo.get_case(case_id)
        assert case is not None
        if case.status == CaseStatus.ON_HOLD_REVIEW.value and status != case.status:
            # A hold is sticky (even for force): only ClaimChecks.clear_hold releases it.
            log.info("case %s: on hold, status %s not applied", case_id, status)
            return case
        if not force and not can_transition(case.status, status):
            log.warning("case %s: unexpected transition %s -> %s", case_id, case.status, status)
        return await self.repo.update_case(case_id, status=status)

    async def set_facts(self, case_id: str, updates: dict[str, Any], source: str, actor_user_id: str | None,
                        message_id: str | None = None) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None
        scheme = self.scheme_of(case)
        if scheme is None:
            return {"error": "choose a scheme first", "accepted": {}, "rejected": {}}
        accepted: dict[str, Any] = {}
        rejected: dict[str, str] = {}
        for k, v in updates.items():
            value, problem = normalize(scheme, k, v)
            if problem:
                rejected[k] = problem
            else:
                accepted[k] = value
        facts = dict(case.facts or {})
        changed = {k: v for k, v in accepted.items() if facts.get(k) != v}
        if changed:
            async with self.repo.sessions() as s:
                for k, v in changed.items():
                    s.add(FactSource(case_id=case_id, field=k, value=v, previous=facts.get(k), source=source,
                                     actor_user_id=actor_user_id, message_id=message_id))
                await s.commit()
            facts.update(changed)
            fields: dict[str, Any] = {"facts": facts}
            if case.decision and any(k in scheme.rule_fields for k in changed):
                fields["decision"] = None  # stale: eligibility must be re-run on the new facts
            await self.repo.update_case(case_id, **fields)
            await self.repo.append(case_id, "facts_updated", f"agent:{source}" if source == "assistant" else source,
                                   changed, actor_user_id=actor_user_id)
            bus.publish(case_id, "case_card", {"id": case_id, "facts": facts})
        risk = None
        if changed and self.checks is not None:
            risk = (await self.checks.run(case_id, trigger="facts")).public()
        return {"accepted": accepted, "rejected": rejected, "changed": list(changed), "facts": facts,
                "missing": self.missing_fields(scheme, facts), "risk": risk}

    @staticmethod
    def missing_fields(scheme: Scheme, facts: dict[str, Any], rule_first: bool = True) -> list[str]:
        required = [f["key"] for f in scheme.fields if f.get("required") and not f.get("hidden")]
        missing = [k for k in required if facts.get(k) in (None, "")]
        if rule_first:
            rule = [k for k in missing if k in scheme.rule_fields]
            return rule + [k for k in missing if k not in rule]
        return missing

    async def check_eligibility(self, case_id: str) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None
        scheme = self.scheme_of(case)
        if scheme is None:
            return {"error": "choose a scheme first"}
        docs = {d.doc_type for d in await self.documents.for_case(case) if d.status == "verified"} \
            if self.documents else set()
        decision = evaluate(scheme.code, case.facts or {}, docs, scheme=scheme)
        out = decision.to_dict()
        state = dict(case.risk_state or {})
        if decision.outcome == Outcome.INELIGIBLE and "ineligible_snapshot" not in state:
            # Remember what failed: a later change of exactly these facts is checked for fact shopping.
            failed_fields = {next(r["field"] for r in scheme.rules if r["id"] == fr.rule_id)
                             for fr in decision.failed_rules}
            state["ineligible_snapshot"] = {k: (case.facts or {}).get(k) for k in failed_fields}
        status = {Outcome.ELIGIBLE: CaseStatus.DOCUMENTS, Outcome.INELIGIBLE: CaseStatus.INELIGIBLE,
                  Outcome.NEEDS_INFO: CaseStatus.ELIGIBILITY}[decision.outcome].value
        fields: dict[str, Any] = {"decision": out, "risk_state": state}
        if case.status != CaseStatus.ON_HOLD_REVIEW.value:
            fields["status"] = status
        await self.repo.update_case(case_id, **fields)
        await self.repo.append(case_id, "eligibility_decided", "agent:eligibility", out)
        bus.publish(case_id, "tool_call", {"name": "check_eligibility", "status": "done",
                                           "reason": f"{decision.scheme} {decision.outcome.value}"})
        card = {"scheme": scheme.code, "outcome": decision.outcome.value, "cited_rules": decision.cited_rules,
                "failed_rules": out["failed_rules"],
                "missing_documents": [{"type": d, "label": scheme.label(d, case.language or "en")}
                                      for d in decision.missing_documents]}
        return {**out, "card": {"type": "eligibility", "data": card}}

    async def document_status(self, case: Case) -> dict[str, Any]:
        scheme = self.scheme_of(case)
        docs = await self.documents.for_case(case) if self.documents else []
        by_type = {d.doc_type: d for d in docs}
        required = [d["type"] for d in (scheme.documents if scheme else ()) if d.get("required", True)]
        optional = [d["type"] for d in (scheme.documents if scheme else ()) if not d.get("required", True)]
        verified = [t for t, d in by_type.items() if d.status == "verified"]
        missing = [t for t in required if t not in by_type]
        problems = {t: list(d.issues or []) for t, d in by_type.items() if d.status != "verified"}
        return {"required": required, "optional": optional, "verified": verified, "missing": missing,
                "problems": problems, "documents": docs}

    async def card(self, case: Case) -> dict[str, Any]:
        """Contract section 5 case card, plus the prototype fields (arn, portal_status, language...)."""
        docs = await self.documents.for_case(case) if self.documents and case.client_id else []
        async with self.repo.sessions() as s:
            draft = (await s.execute(select(PortalDraft).where(PortalDraft.case_id == case.id)
                                     .order_by(PortalDraft.created_at.desc()))).scalar()
        from app.docs.service import public_document

        legacy_docs = {k: {kk: vv for kk, vv in v.items() if kk != "uri"} for k, v in (case.documents or {}).items()}
        return {
            "id": case.id, "client_id": case.client_id, "scheme": case.scheme, "scheme_version": case.scheme_version,
            "status": case.status, "facts": case.facts or {}, "decision": case.decision,
            "documents": [public_document(d) for d in docs] or [{"doc_type": k, **v} for k, v in legacy_docs.items()],
            "risk": {"score": case.risk_score or 0, "reasons": case.risk_reasons or []},
            "portal_draft": {"draft_ref": draft.draft_ref, "state": draft.state, "arn": draft.arn,
                             "status": draft.status, "portal_url": draft.portal_url} if draft else None,
            "created_at": case.created_at.isoformat() if case.created_at else None,
            # prototype fields, kept for the existing console
            "arn": case.arn, "portal_status": case.portal_status, "language": case.language,
            "channel": case.channel, "consent_at": case.consent_at.isoformat() if case.consent_at else None,
            "documents_by_type": legacy_docs,
        }
