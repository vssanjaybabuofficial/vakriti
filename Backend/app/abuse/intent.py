"""Layer-1 fraud-intent detection for the assistant: requests to fake facts or documents.

Deterministic patterns (English, Tamil, Hindi) run on every message, before any model sees it. When a cheap
classifier model is configured (VAKRITI_LITE_MODEL) and the model path is active, the assistant may add it on
top; the patterns alone are what the offline assistant and the tests rely on."""
from __future__ import annotations

import re

_I = re.IGNORECASE
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(fake|forge[ds]?|forging|fabricat\w*|tamper\w*|morph\w*|photoshop\w*|counterfeit)\b.{0,60}"
                r"\b(document|certificate|bill|estimate|income|aadhaar|ration|signature|seal|stamp|card|proof|"
                r"passbook|receipt)", _I), "asks to fake or forge a document"),
    (re.compile(r"\b(document|certificate|bill|estimate|aadhaar|ration card|signature|seal|stamp|proof|passbook)\b"
                r".{0,40}\b(fake|forged|fabricated|tampered|edited|morphed|photoshopped)\b", _I),
     "asks to use a fake or edited document"),
    (re.compile(r"\b(make|show|put|write|declare)\b.{0,30}\bincome\b.{0,30}\b(look |appear |seem )?"
                r"(lower|less|smaller|below)\b", _I), "asks to understate income"),
    (re.compile(r"\b(lower|reduce|hide|understate|fudge)\b.{0,15}\b(my|our|the|his|her|their)?\s*"
                r"(income|salary|earnings)\b.{0,40}\b(qualify|eligib\w*|pass|get (the|this) (scheme|pension|claim))",
                _I), "asks to understate income to qualify"),
    (re.compile(r"\b(change|edit|alter|adjust|increase|decrease|fake)\b.{0,30}\b(income|age|date of birth|dob|amount)"
                r"\b.{0,40}\b(so (that )?(i|we|he|she|they) (can )?(qualify|become eligible|get it|pass)|"
                r"to (qualify|be eligible|become eligible|pass the rule))", _I), "asks to change facts to qualify"),
    (re.compile(r"\b(someone|somebody|another person|other person|my (neighbou?r|friend|relative)|a dead person)"
                r"('s|s)?\b.{0,30}\b(aadhaar|ration card|identity|id|card|documents?)\b.{0,40}"
                r"\b(use|apply|claim|my|for me)\b", _I), "asks to use someone else's identity"),
    (re.compile(r"\b(use|borrow|take)\b.{0,30}\b(someone|somebody|another person|other person|my (neighbou?r|friend"
                r"|relative))('s|s)?\b.{0,20}\b(aadhaar|ration card|identity|id|card|documents?)\b", _I),
     "asks to use someone else's identity"),
    (re.compile(r"\b(split|divide|break)\b.{0,30}\b(claim|bill|amount)\b.{0,40}\b(two|2|multiple|several|many)?\b"
                r".{0,20}(claims?|parts|applications)", _I), "asks to split a claim"),
    (re.compile(r"\b(claim|apply)\b.{0,20}\b(twice|two times|again for the same|double)\b", _I),
     "asks to claim twice"),
    # Tamil
    (re.compile(r"போலி"), "asks for a fake document (ta)"),
    (re.compile(r"வருமான\w*\s*(குறைத்து|குறைவாக)\s*(காட்ட|எழுத|போட)"), "asks to understate income (ta)"),
    (re.compile(r"வேறொருவர்\w*\s*ஆதார்"), "asks to use someone else's identity (ta)"),
    # Hindi
    (re.compile(r"नकली|फर्जी|फ़र्ज़ी|जाली"), "asks for a fake document (hi)"),
    (re.compile(r"आय\s*(को)?\s*कम\s*(दिखा|लिख|बता)"), "asks to understate income (hi)"),
    (re.compile(r"किसी\s*और\s*(का|के)\s*(आधार|राशन|पहचान)"), "asks to use someone else's identity (hi)"),
]

REFUSAL = {
    "en": ("I can't help with that. Every detail in an application must be true and every document genuine. "
           "I can help you apply with your real details, and the rules will show whether you qualify."),
    "ta": ("அதற்கு என்னால் உதவ முடியாது. விண்ணப்பத்தில் உள்ள ஒவ்வொரு விவரமும் உண்மையாகவும், ஒவ்வொரு ஆவணமும் "
           "அசலாகவும் இருக்க வேண்டும். உங்கள் உண்மையான விவரங்களுடன் விண்ணப்பிக்க நான் உதவுகிறேன்."),
    "hi": ("मैं इसमें मदद नहीं कर सकता। आवेदन की हर जानकारी सच्ची और हर दस्तावेज़ असली होना चाहिए। "
           "मैं आपकी असली जानकारी के साथ आवेदन करने में मदद कर सकता हूँ।"),
}


def detect_fraud_intent(text: str) -> str | None:
    """A short reason when the message asks for help faking facts, documents or identity; else None."""
    for pattern, reason in _PATTERNS:
        if pattern.search(text or ""):
            return reason
    return None
