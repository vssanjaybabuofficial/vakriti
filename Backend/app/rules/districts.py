"""Districts a citizen can live in: the 38 districts of Tamil Nadu, with the spellings people actually say.

The scheme YAMLs carry the same list under `lists.districts` (a published scheme body must stand on its own);
tests/test_districts.py keeps the two in step. `find_district` turns free speech ("Trichy", "திருச்சி",
"चेन्नई") into the canonical name the rules and the portal form use.
"""

from __future__ import annotations

import re

# canonical English name -> Tamil name
TAMIL_NADU: dict[str, str] = {
    "Ariyalur": "அரியலூர்",
    "Chengalpattu": "செங்கல்பட்டு",
    "Chennai": "சென்னை",
    "Coimbatore": "கோயம்புத்தூர்",
    "Cuddalore": "கடலூர்",
    "Dharmapuri": "தர்மபுரி",
    "Dindigul": "திண்டுக்கல்",
    "Erode": "ஈரோடு",
    "Kallakurichi": "கள்ளக்குறிச்சி",
    "Kancheepuram": "காஞ்சிபுரம்",
    "Kanniyakumari": "கன்னியாகுமரி",
    "Karur": "கரூர்",
    "Krishnagiri": "கிருஷ்ணகிரி",
    "Madurai": "மதுரை",
    "Mayiladuthurai": "மயிலாடுதுறை",
    "Nagapattinam": "நாகப்பட்டினம்",
    "Namakkal": "நாமக்கல்",
    "Nilgiris": "நீலகிரி",
    "Perambalur": "பெரம்பலூர்",
    "Pudukkottai": "புதுக்கோட்டை",
    "Ramanathapuram": "இராமநாதபுரம்",
    "Ranipet": "இராணிப்பேட்டை",
    "Salem": "சேலம்",
    "Sivaganga": "சிவகங்கை",
    "Tenkasi": "தென்காசி",
    "Thanjavur": "தஞ்சாவூர்",
    "Theni": "தேனி",
    "Thoothukudi": "தூத்துக்குடி",
    "Tiruchirappalli": "திருச்சிராப்பள்ளி",
    "Tirunelveli": "திருநெல்வேலி",
    "Tirupathur": "திருப்பத்தூர்",
    "Tiruppur": "திருப்பூர்",
    "Tiruvallur": "திருவள்ளூர்",
    "Tiruvannamalai": "திருவண்ணாமலை",
    "Tiruvarur": "திருவாரூர்",
    "Vellore": "வேலூர்",
    "Viluppuram": "விழுப்புரம்",
    "Virudhunagar": "விருதுநகர்",
}
DISTRICTS: list[str] = list(TAMIL_NADU)

# other spellings, old names, short forms and Hindi -> canonical name
ALIASES: dict[str, str] = {
    "madras": "Chennai", "chengalpet": "Chengalpattu", "chengleput": "Chengalpattu", "kovai": "Coimbatore",
    "kanchipuram": "Kancheepuram", "kanchi": "Kancheepuram", "kanyakumari": "Kanniyakumari",
    "nagercoil": "Kanniyakumari", "the nilgiris": "Nilgiris", "ooty": "Nilgiris", "udhagamandalam": "Nilgiris",
    "pudukottai": "Pudukkottai", "ramnad": "Ramanathapuram", "sivagangai": "Sivaganga", "tanjore": "Thanjavur",
    "tuticorin": "Thoothukudi", "trichy": "Tiruchirappalli", "tiruchi": "Tiruchirappalli",
    "tiruchirapalli": "Tiruchirappalli", "nellai": "Tirunelveli", "tirupattur": "Tirupathur",
    "tirupur": "Tiruppur", "thiruvallur": "Tiruvallur", "thiruvannamalai": "Tiruvannamalai",
    "thiruvarur": "Tiruvarur", "villupuram": "Viluppuram",
    # Tamil short and colloquial forms
    "திருச்சி": "Tiruchirappalli", "கோவை": "Coimbatore", "நெல்லை": "Tirunelveli", "தஞ்சை": "Thanjavur",
    "ஊட்டி": "Nilgiris", "ராமநாதபுரம்": "Ramanathapuram", "ராணிப்பேட்டை": "Ranipet", "காஞ்சி": "Kancheepuram",
    # Hindi
    "चेन्नई": "Chennai", "चेंगलपट्टू": "Chengalpattu", "मदुरै": "Madurai", "कोयंबटूर": "Coimbatore",
    "सेलम": "Salem", "वेल्लोर": "Vellore", "तिरुचिरापल्ली": "Tiruchirappalli", "कांचीपुरम": "Kancheepuram",
    "कन्याकुमारी": "Kanniyakumari", "तिरुनेलवेली": "Tirunelveli", "इरोड": "Erode", "तंजावुर": "Thanjavur",
}

ASK = {
    "en": "Which district do you live in? For example Chennai, Chengalpattu or Madurai.",
    "ta": "நீங்கள் எந்த மாவட்டத்தில் வசிக்கிறீர்கள்? உதாரணமாக சென்னை, செங்கல்பட்டு அல்லது மதுரை.",
    "hi": "आप किस ज़िले में रहते हैं? जैसे चेन्नई, चेंगलपट्टू या मदुरै।",
}


def _spellings() -> list[tuple[str, str]]:
    pairs = {name.lower(): name for name in DISTRICTS}
    pairs.update({ta: name for name, ta in TAMIL_NADU.items()})
    pairs.update({k.lower(): v for k, v in ALIASES.items()})
    return sorted(pairs.items(), key=lambda kv: -len(kv[0]))  # longest first: "the nilgiris" before "nilgiris"


SPELLINGS: list[tuple[str, str]] = _spellings()


def find_district(text: str) -> str | None:
    """The district named in `text`, as its canonical name, or None. Latin spellings match whole words only."""
    low = str(text).lower()
    for spelling, name in SPELLINGS:
        if spelling.isascii():
            if re.search(rf"(?<![a-z]){re.escape(spelling)}(?![a-z])", low):
                return name
        elif spelling in low:
            return name
    return None


def district_synonyms() -> dict[str, str]:
    """Every non-canonical spelling -> canonical name, longest first (the enum normaliser's synonyms)."""
    return {spelling: name for spelling, name in SPELLINGS if spelling != name.lower()}
