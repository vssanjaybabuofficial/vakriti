from app.docs.names import name_similarity, names_match
from app.guardian.readback import build_readback, indian_amount
from app.security.masking import mask_payload, mask_text, verhoeff_valid

VALID_AADHAAR = "234123412346"  # Verhoeff-valid test number


def test_verhoeff():
    assert verhoeff_valid(VALID_AADHAAR)
    assert not verhoeff_valid("234123412345")


def test_mask_text_masks_valid_aadhaar_only():
    assert mask_text(f"my aadhaar {VALID_AADHAAR[:4]} {VALID_AADHAAR[4:8]} {VALID_AADHAAR[8:]}") == "my aadhaar XXXX-XXXX-2346"
    assert "333012345678" in mask_text("ration 333012345678")  # not Verhoeff-valid -> untouched


def test_mask_payload_fields():
    out = mask_payload({"otp": "123456", "aadhaar": VALID_AADHAAR, "phone": "9876543210", "nested": {"otp": "1"}})
    assert out == {"otp": "******", "aadhaar": "XXXX-XXXX-2346", "phone": "XXXXXX3210", "nested": {"otp": "******"}}


def test_indian_amount():
    assert indian_amount(120000) == "₹1,20,000"
    assert indian_amount(12500000) == "₹1,25,00,000"
    assert indian_amount(999) == "₹999"


def test_readback_tamil():
    text = build_readback({"beneficiary_name": "Murugesan", "claim_amount": 125000}, "ta")
    assert "₹1,25,000" in text and text.endswith("Sari-aa?")


def test_name_matching():
    assert names_match("Murugesan", "S. Murugesan")
    assert names_match("Murugesan S", "S Murugesan")
    assert names_match("Lakshmi", "Laxmi") or name_similarity("Lakshmi", "Laxmi") > 0.6
    assert not names_match("Murugesan", "Murugan")


async def test_concurrent_audit_appends_keep_the_hash_chain(repo):
    import asyncio

    case = await repo.create_case()
    await asyncio.gather(*(repo.append(case.id, f"event_{i}", "system", {"i": i}) for i in range(20)))
    assert await repo.verify_chain(case.id)
