"""Keyword / regex extraction for the offline assistant (VAKRITI_FAKE_LLM=true or Gemini unavailable).

Deliberately simple and predictable: English plus a few Tamil and Hindi keywords. Values found here are still
validated by `cases.normalize` against the scheme's fields; rules, not this code, decide eligibility."""
from __future__ import annotations

import re
from typing import Any

from app.assistant.cases import NO, YES, normalize, parse_amount
from app.rules.engine import Scheme

_I = re.IGNORECASE
_NAME = r"([A-Za-z஀-௿ऀ-ॿ][A-Za-z஀-௿ऀ-ॿ.' ]{1,60}?)"
_END = r"(?=\s*(?:[,.;!?]|\band\b|\bwith\b|\bfrom\b|\bborn\b|\bage\b|\bmy\b|\bincome\b|\bphone\b|\bmobile\b|$))"
_AMOUNT = r"((?:₹|rs\.?|inr)?\s*\d[\d,]*(?:\.\d+)?\s*(?:lakhs?|lacs?|latcham|லட்சம்|लाख|thousand|k\b|ஆயிரம்|हज़ार|हजार)?)"

NAME_PATTERNS = [
    re.compile(r"\b(?:patient|beneficiary|applicant)(?:'s)?\s+name\s*(?:is|:|-)?\s*" + _NAME + _END, _I),
    re.compile(r"\b(?:my|his|her)\s+name\s*(?:is|:|-)\s*" + _NAME + _END, _I),
    re.compile(r"^\s*name\s*(?:is|:|-)\s*" + _NAME + _END, _I),
    re.compile(r"\b(?:i am|i'm|this is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z.]*){0,3})" + _END),
    re.compile(r"(?:என்\s*பெயர்|பெயர்)\s*[:\-]?\s*" + _NAME + r"(?=\s*(?:[,.]|$))"),
    re.compile(r"(?:मेरा\s*नाम|नाम)\s*[:\-]?\s*" + _NAME + r"(?=\s*(?:है|[,.।]|$))"),
]
RELATIVE = re.compile(r"\b(?:father|husband|wife|spouse)(?:'s)?\s+name\s*(?:is|:|-)?\s*" + _NAME + _END, _I)
INCOME = re.compile(r"\b(?:income|earn\w*|salary|வருமானம்|आय|कमाई)\D{0,30}?" + _AMOUNT, _I)
INCOME_AFTER = re.compile(_AMOUNT + r"\s*(?:per year|a year|yearly|annual\w*)?\s*(?:family\s+)?income", _I)
CLAIM = re.compile(r"\b(?:claim|amount|cost|bill|estimate|charges?|fees?|தொகை|राशि)\D{0,30}?" + _AMOUNT, _I)
RATION = re.compile(r"\bration(?:\s*card)?(?:\s*(?:no\.?|number|num|#))?\s*(?:is|:|-)?\s*([A-Za-z0-9][A-Za-z0-9 -]{8,18}"
                    r"[A-Za-z0-9])", _I)
MOBILE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{4}[\s-]?\d{5})(?!\d)")
DATE = re.compile(r"\b(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4})\b")
BORN_YEAR = re.compile(r"\bborn\s+(?:in\s+)?(\d{4})\b", _I)
ACCOUNT = re.compile(r"\b(?:account|a/c|acc)(?:\s*(?:no\.?|number|num))?\s*(?:is|:|-)?\s*(\d{9,18})\b", _I)
IFSC = re.compile(r"\b([A-Za-z]{4}0[A-Za-z0-9]{6})\b")
ADDRESS = re.compile(r"\b(?:address\s*(?:is|:|-)?|i live at|we live at|living at)\s*(.{5,160}?)(?=\s*(?:[.;]|$))", _I)
PURPOSE = re.compile(r"\b(?:purpose\s*(?:is|:|-)?|needed for|need it for|for the purpose of)\s*(.{3,100}?)"
                     r"(?=\s*(?:[.;]|$))", _I)
SOURCE = re.compile(r"\b(?:source of income|income source|we (?:do|work in)|work as|working as)\s*(?:is|:|-)?\s*"
                    r"(.{3,60}?)(?=\s*(?:[,.;]|$))", _I)
SOURCE_WORDS = {"farming": "Farming", "agriculture": "Farming", "daily wage": "Daily wages", "labour": "Daily wages",
                "coolie": "Daily wages", "business": "Business", "shop": "Business", "salary": "Salary",
                "விவசாயம்": "Farming", "खेती": "Farming", "मजदूरी": "Daily wages"}
COMMUNITY = re.compile(r"\bcommunity\s*(?:is|:|-)?\s*([A-Za-z ]{2,40}?)(?=\s*(?:[,.;]|$))", _I)
GENDER = {"male": "Male", "man": "Male", "female": "Female", "woman": "Female", "ஆண்": "Male", "பெண்": "Female",
          "पुरुष": "Male", "महिला": "Female"}
DISTRICT = {"north": "North District", "south": "South District", "வடக்கு": "North District",
            "தெற்கு": "South District", "उत्तर": "North District", "दक्षिण": "South District"}
PENSION_NO = re.compile(r"\b(no other pension|not (?:receiving|getting) (?:any )?(?:other )?pension|"
                        r"no pension|don'?t get (?:any )?pension)\b", _I)
PENSION_YES = re.compile(r"\b(already (?:get|receive|getting|receiving) (?:a |another |other )?pension|"
                         r"receiving (?:a |another |other )?pension)\b", _I)

DONE_WORDS = {"done", "uploaded", "finished", "ok done", "that's all", "முடிந்தது", "முடிஞ்சது", "हो गया", "हो गए"}
LATER_WORDS = {"later", "skip", "not now", "without documents", "பின்னர்", "அப்புறம்", "बाद में"}
GREETINGS = {"hi", "hello", "hey", "vanakkam", "namaste", "வணக்கம்", "नमस्ते", "good morning"}
QUESTION_WORDS = ("what", "which", "how", "when", "who", "do i need", "documents needed", "என்ன", "எந்த", "क्या",
                  "कौन", "कैसे")
DOC_WORDS = ("document", "documents", "papers", "ஆவண", "दस्तावेज़", "दस्तावेज")
GOV_WORDS = ("scheme", "service", "apply", "application", "certificate", "pension", "claim", "hospital", "portal",
             "status", "arn", "draft", "e-sevai", "government", "ration", "aadhaar", "income", "help", "form",
             "திட்டம்", "விண்ணப்ப", "சான்றிதழ்", "योजना", "आवेदन", "प्रमाण", "पेंशन")


def _words(text: str) -> set[str]:
    return set(re.findall(r"[\w஀-௿ऀ-ॿ']+", text.lower()))


def _has_phrase(text: str, phrases: set[str]) -> bool:
    low = " ".join(text.lower().split())
    return any(re.search(rf"(?<![\w஀-௿ऀ-ॿ]){re.escape(p)}(?![\w஀-௿ऀ-ॿ])",
                         low) for p in phrases)


def is_yes(text: str) -> bool:
    w = _words(text)
    return bool(w & (YES | {"approve", "approved", "correct", "right", "sari", "சரி", "ठीक", "confirm", "ok", "okay"})) \
        and not is_no(text)


def is_no(text: str) -> bool:
    w = _words(text)
    return bool(w & (NO - {"none"} | {"wrong", "cancel", "தவறு", "गलत"}))


def is_done(text: str) -> bool:
    return _has_phrase(text, DONE_WORDS)


def is_later(text: str) -> bool:
    return _has_phrase(text, LATER_WORDS)


def is_greeting(text: str) -> bool:
    w = _words(text)
    return bool(w) and len(w) <= 3 and bool(w & GREETINGS)


def is_question(text: str) -> bool:
    low = text.lower()
    return "?" in text or any(low.startswith(q) or f" {q} " in f" {low} " for q in QUESTION_WORDS)


def asks_documents(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in DOC_WORDS) and is_question(text)


def government_topic(text: str, schemes: list[Scheme]) -> bool:
    low = text.lower()
    return any(w in low for w in GOV_WORDS) or detect_scheme(text, schemes) is not None


def detect_scheme(text: str, schemes: list[Scheme]) -> str | None:
    low = text.lower()
    best, best_hits = None, 0
    for s in schemes:
        if s.code.lower() in _words(text):
            return s.code
        hits = sum(1 for words in (s.intake_hints.get("keywords") or {}).values() for w in words if w.lower() in low)
        if hits > best_hits:
            best, best_hits = s.code, hits
    return best


def _first(pattern: re.Pattern[str], text: str) -> str | None:
    m = pattern.search(text)
    return m.group(1).strip(" .,'") if m else None


def extract(text: str, scheme: Scheme, pending: str | None = None) -> dict[str, Any]:
    """Raw candidate values for the scheme's fields found in `text`; `pending` is the field just asked for."""
    keys = {f["key"] for f in scheme.fields}
    out: dict[str, Any] = {}
    name_key = next((k for k in ("beneficiary_name", "applicant_name") if k in keys), None)
    if name_key:
        for p in NAME_PATTERNS:
            v = _first(p, text)
            if v and len(v.split()) <= 5:
                out[name_key] = v.title() if v.isascii() else v
                break
    if "father_or_spouse_name" in keys and (v := _first(RELATIVE, text)):
        out["father_or_spouse_name"] = v.title() if v.isascii() else v
        if out.get(name_key or "") == out["father_or_spouse_name"]:
            out.pop(name_key or "", None)
    if "annual_family_income" in keys and (v := _first(INCOME, text) or _first(INCOME_AFTER, text)):
        out["annual_family_income"] = parse_amount(v)
    if "claim_amount" in keys and (v := _first(CLAIM, text)):
        out["claim_amount"] = parse_amount(v)
    if "ration_card_number" in keys and (v := _first(RATION, text)):
        compact = re.sub(r"[\s-]", "", v).upper()
        if 10 <= len(compact) <= 14:
            out["ration_card_number"] = compact
    if "mobile" in keys and (v := _first(MOBILE, text)):
        out["mobile"] = re.sub(r"\D", "", v)
    if "date_of_birth" in keys:
        v = _first(DATE, text) or _first(BORN_YEAR, text)
        if v:
            out["date_of_birth"] = v
    if "bank_account_number" in keys and (v := _first(ACCOUNT, text)):
        out["bank_account_number"] = v
    if "ifsc" in keys and (v := _first(IFSC, text)):
        out["ifsc"] = v.upper()
    if "address" in keys and (v := _first(ADDRESS, text)):
        out["address"] = v
    if "purpose" in keys and (v := _first(PURPOSE, text)):
        out["purpose"] = v
    if "income_source" in keys:
        v = _first(SOURCE, text)
        if v is None:
            low = text.lower()
            v = next((label for w, label in SOURCE_WORDS.items() if w in low), None)
        if v:
            out["income_source"] = v
    if "community" in keys and (v := _first(COMMUNITY, text)):
        out["community"] = v
    low_words = _words(text)
    if "gender" in keys:
        g = next((GENDER[w] for w in GENDER if w in low_words), None)
        if g:
            out["gender"] = g
    if "district" in keys:
        d = next((label for w, label in DISTRICT.items() if w in low_words or w in text), None)
        if d:
            out["district"] = d
    if "other_pension" in keys:
        if PENSION_NO.search(text):
            out["other_pension"] = "no"
        elif PENSION_YES.search(text):
            out["other_pension"] = "yes"
    for key in ("hospital", "package"):  # enum fields matched against the scheme's lists/maps and synonyms
        if key in keys and key != pending:
            value, problem = normalize(scheme, key, text)
            if not problem:
                out[key] = value
    if pending and pending in keys and pending not in out:
        out[pending] = _pending_value(text, scheme, pending)
    return {k: v for k, v in out.items() if v not in (None, "")}


def _pending_value(text: str, scheme: Scheme, key: str) -> Any:
    """The user answered the question we asked: treat the whole reply as that field's value."""
    f = scheme.get_field(key) or {}
    raw = re.sub(r"^\s*(it is|it's|its|this is|that is|the|my|our)\s+", "", text.strip(), flags=_I).strip(" .")
    if f.get("type") == "number":
        return parse_amount(raw)
    if f.get("type") == "phone":
        m = MOBILE.search(raw)
        return re.sub(r"\D", "", m.group(1)) if m else raw
    if f.get("type") == "date":
        return _first(DATE, raw) or raw
    if key in ("beneficiary_name", "applicant_name", "father_or_spouse_name"):
        for p in NAME_PATTERNS:
            if v := _first(p, raw):
                return v.title() if v.isascii() else v
        return raw.title() if raw.isascii() and len(raw.split()) <= 5 else raw
    return raw
