from app.rules.engine import Outcome, evaluate, suggest_schemes
from tests.conftest import GOOD_FACTS


def test_cmchis_eligible_cites_rules():
    d = evaluate("CMCHIS", GOOD_FACTS)
    assert d.outcome == Outcome.ELIGIBLE
    assert "R-114" in d.cited_rules and "R-130" in d.cited_rules


def test_income_over_limit_fails_r114():
    d = evaluate("CMCHIS", {**GOOD_FACTS, "annual_family_income": 250000})
    assert d.outcome == Outcome.INELIGIBLE
    assert [r.rule_id for r in d.failed_rules] == ["R-114"]


def test_amount_over_package_rate_fails_r130():
    d = evaluate("CMCHIS", {**GOOD_FACTS, "claim_amount": 125000})
    assert "R-130" in [r.rule_id for r in d.failed_rules]


def test_missing_fact_needs_info():
    facts = {k: v for k, v in GOOD_FACTS.items() if k != "annual_family_income"}
    d = evaluate("CMCHIS", facts)
    assert d.outcome == Outcome.NEEDS_INFO
    assert "annual_family_income" in d.missing_facts


def test_hospital_name_is_case_and_space_insensitive():
    assert evaluate("CMCHIS", {**GOOD_FACTS, "hospital": "rajiv  gandhi gh"}).outcome == Outcome.ELIGIBLE


def test_missing_documents_listed():
    d = evaluate("CMCHIS", GOOD_FACTS, {"aadhaar"})
    assert set(d.missing_documents) == {"ration_card", "hospital_estimate", "income_certificate"}


def test_suggest_prefers_eligible_scheme():
    ranked = suggest_schemes(GOOD_FACTS)  # no Ayushman card -> PMJAY ineligible
    assert ranked[0].scheme == "CMCHIS"


def test_unstated_ration_card_needs_info_not_ineligible():
    facts = {k: v for k, v in GOOD_FACTS.items() if k != "ration_card_number"}
    d = evaluate("CMCHIS", facts)
    assert d.outcome == Outcome.NEEDS_INFO and "ration_card_number" in d.missing_facts
    assert not d.failed_rules
