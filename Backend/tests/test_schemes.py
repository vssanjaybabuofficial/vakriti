"""M4: DHAS/DEP/DIC YAMLs, new rule ops, SchemeRegistry (seed, versions, rollback), GET /api/schemes,
allowed_fields from the scheme."""
from datetime import date

import pytest

from app.agents.intake import ALLOWED_FIELDS, allowed_fields, numeric_fields
from app.rules.engine import Outcome, evaluate, load_schemes, scheme_from_dict
from app.rules.registry import SchemeRegistry

LANGS = ("en", "ta", "hi")


def test_new_scheme_yamls_are_complete():
    schemes = load_schemes()
    for code, fee in (("DHAS", 0), ("DEP", 0), ("DIC", 60)):
        s = schemes[code]
        assert s.fee == fee and s.portal["service_code"] == code
        assert all(s.name(lang) for lang in LANGS)
        for f in s.fields:
            assert all((f.get("label") or {}).get(lang) for lang in LANGS), (code, f["key"])
        for d in s.documents:
            assert d.get("max_kb") == 200 and all(s.label(d["type"], lang) for lang in LANGS)
        portal_facts = {f["fact"] for step in s.portal["steps"] for f in step.get("fields", [])}
        assert portal_facts <= {f["key"] for f in s.fields}, code  # every portal field is a scheme field
        assert set(s.rule_fields) <= {f["key"] for f in s.fields}, code
        assert s.intake_hints.get("keywords")
    # the prototype schemes still load (kept, not deleted)
    assert "CMCHIS" in schemes


def test_dhas_rules():
    facts = {"state": "DS", "ration_card_number": "ABCD123456", "annual_family_income": 90000,
             "hospital": "Lakeside Heart Centre", "package": "Cardiac CABG", "claim_amount": 120000}
    d = evaluate("DHAS", facts)
    assert d.outcome == Outcome.ELIGIBLE and d.cited_rules == ["R-301", "R-302", "R-303", "R-304", "R-305", "R-306"]
    d = evaluate("DHAS", {**facts, "claim_amount": 150000})
    assert d.outcome == Outcome.INELIGIBLE and [r.rule_id for r in d.failed_rules] == ["R-306"]
    d = evaluate("DHAS", {**facts, "hospital": "Somewhere Else"})
    assert [r.rule_id for r in d.failed_rules] == ["R-304"]


def test_new_rule_ops():
    raw = {"scheme": "T", "version": "t1", "display_name": {"en": "Test"},
           "rules": [{"id": "A", "text": "age", "field": "dob", "op": "age_gte", "value": 60},
                     {"id": "B", "text": "band", "field": "score", "op": "between", "min": 10, "max": 20},
                     {"id": "C", "text": "min", "field": "land", "op": "gte", "value": 1},
                     {"id": "D", "text": "no pension", "field": "pension", "op": "not_present"}]}
    s = scheme_from_dict(raw)
    base = {"dob": "1950-03-15", "score": 15, "land": 2, "as_of": "2026-01-01"}
    assert evaluate("T", base, scheme=s).outcome == Outcome.ELIGIBLE  # pension absent passes not_present
    for bad, rule in (({"dob": "2000-01-01"}, "A"), ({"score": 25}, "B"), ({"score": 9.5}, "B"),
                      ({"land": 0.5}, "C"), ({"pension": "Old age pension"}, "D")):
        d = evaluate("T", {**base, **bad}, scheme=s)
        assert d.outcome == Outcome.INELIGIBLE and [r.rule_id for r in d.failed_rules] == [rule], bad
    assert evaluate("T", {**base, "pension": "no"}, scheme=s).outcome == Outcome.ELIGIBLE
    # age boundary: exactly 60 on the as_of date passes, a day younger does not
    assert evaluate("T", {**base, "dob": "1966-01-01"}, scheme=s).outcome == Outcome.ELIGIBLE
    assert evaluate("T", {**base, "dob": "1966-01-02"}, scheme=s).outcome == Outcome.INELIGIBLE
    # a missing or unreadable date is "needs info", never "ineligible"
    assert evaluate("T", {k: v for k, v in base.items() if k != "dob"}, scheme=s).outcome == Outcome.NEEDS_INFO
    assert evaluate("T", {**base, "dob": "someday"}, scheme=s).outcome == Outcome.NEEDS_INFO


def test_dep_age_rule_uses_today():
    sixty_one = date.today().replace(year=date.today().year - 61).isoformat()
    facts = {"date_of_birth": sixty_one, "annual_family_income": 50000, "other_pension": "no",
             "bank_account_number": "123456789012", "ifsc": "DEMO0001234"}
    assert evaluate("DEP", facts).outcome == Outcome.ELIGIBLE
    assert evaluate("DEP", {**facts, "other_pension": "yes"}).outcome == Outcome.INELIGIBLE


def test_allowed_fields_come_from_the_scheme():
    dep = load_schemes()["DEP"]
    assert "date_of_birth" in allowed_fields(dep) and "claim_amount" not in allowed_fields(dep)
    assert "annual_family_income" in numeric_fields(dep)
    assert {"beneficiary_name", "claim_amount"} <= ALLOWED_FIELDS  # prototype alias kept


async def test_registry_seed_versions_and_rollback(repo):
    reg = SchemeRegistry(repo, ["DHAS", "DEP", "DIC"])
    assert await reg.seed() == 3
    assert await reg.seed() == 0  # idempotent
    await reg.load()
    assert [s.code for s in reg.public()] == ["DHAS", "DEP", "DIC"]
    assert not reg.is_public("CMCHIS")
    from app.store.entities import SchemeVersion

    body = dict(reg.active("DIC").body)
    body["version"], body["fee"] = "dic_v2", 80
    async with repo.sessions() as s:
        s.add(SchemeVersion(code="DIC", version="dic_v2", status="draft", body=body, source="policy"))
        await s.commit()
    await reg.load()
    assert reg.active("DIC").version == "dic_v1"
    assert (await reg.activate("DIC", "dic_v2")).fee == 80
    assert reg.get("DIC", "dic_v1").fee == 60  # cases pinned to v1 keep v1
    assert (await reg.activate("DIC", "dic_v1")).version == "dic_v1"  # rollback
    assert {v["version"]: v["status"] for v in await reg.versions("DIC")} == {"dic_v1": "active",
                                                                             "dic_v2": "retired"}
    with pytest.raises(KeyError):
        await reg.activate("DIC", "nope")


async def test_get_schemes_endpoint(api):
    r = await api.get("/api/schemes")
    assert r.status_code == 200
    items = {s["code"]: s for s in r.json()}
    assert set(items) == {"DHAS", "DEP", "DIC"}
    dhas = items["DHAS"]
    assert set(dhas) == {"code", "version", "kind", "display_name", "fee", "fields", "documents"}
    assert dhas["version"] == "dhas_v1" and dhas["kind"] == "claim" and set(dhas["display_name"]) == set(LANGS)
    assert "state" not in {f["key"] for f in dhas["fields"]}  # hidden field
    assert {"key", "type", "required", "label"} == set(dhas["fields"][0])
    assert {"type", "required", "label"} == set(dhas["documents"][0])
    assert items["DIC"]["fee"] == 60
