"""Cross-document name matching tuned for Indian names (initials, order, transliteration variants)."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

_VARIANTS = [
    (r"ksh", "x"), (r"ks", "x"), (r"aa", "a"), (r"ee", "i"), (r"oo", "u"), (r"th", "t"), (r"dh", "d"), (r"sh", "s"),
    (r"zh", "l"), (r"v", "w"), (r"y$", "i"), (r"(.)\1", r"\1"),
]


def _canon_token(tok: str) -> str:
    tok = tok.lower()
    for pat, rep in _VARIANTS:
        tok = re.sub(pat, rep, tok)
    return tok


def tokens(name: str) -> list[str]:
    name = unicodedata.normalize("NFKC", name)
    raw = re.split(r"[\s.,]+", name.strip())
    return [t for t in raw if t]


def name_similarity(a: str, b: str) -> float:
    """1.0 = same person name; initials are ignored when the other name lacks them."""
    ta, tb = tokens(a), tokens(b)
    full_a = sorted(_canon_token(t) for t in ta if len(t) > 1)
    full_b = sorted(_canon_token(t) for t in tb if len(t) > 1)
    if not full_a or not full_b:
        return 0.0
    # Compare the multiset of full tokens, order-insensitive (Tamil "S. Murugesan" == "Murugesan S").
    joined = SequenceMatcher(None, " ".join(full_a), " ".join(full_b)).ratio()
    # Best token-level alignment for the principal name.
    best = max(SequenceMatcher(None, x, y).ratio() for x in full_a for y in full_b)
    return round(max(joined, 0.6 * joined + 0.4 * best if len(full_a) != len(full_b) else joined), 3)


def names_match(a: str, b: str, threshold: float = 0.92) -> bool:
    return name_similarity(a, b) >= threshold
