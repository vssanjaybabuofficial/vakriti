"""Seed semantic memory from the versioned scheme YAML and a small code-mixed glossary. Idempotent."""
from __future__ import annotations

from app.config import get_settings
from app.memory.store import MemoryStore
from app.rules.engine import load_schemes

GLOSSARY: dict[str, tuple[str, str]] = {
    # term: (meaning, normalisation hint)
    "latcham": ("Tamil: one lakh", "100000"),
    "lakh": ("one hundred thousand", "100000"),
    "aayiram": ("Tamil: thousand", "1000"),
    "hazaar": ("Hindi: thousand", "1000"),
    "sawa": ("Hindi सवा: one and a quarter", "x1.25"),
    "dhai": ("Hindi ढाई: two and a half", "x2.5"),
    "illa illa": ("Tamil: no no — a self-correction follows", "keep the corrected value"),
    "nahi nahi": ("Hindi: no no — a self-correction follows", "keep the corrected value"),
    "bypass": ("heart bypass surgery", "Cardiac CABG"),
    "heart operation": ("cardiac surgery", "Cardiac CABG"),
    "kannu operation": ("Tamil: eye operation", "Cataract Surgery"),
    "smart card": ("ration card (smart card)", "ration_card_number"),
}


async def seed_semantic(memory: MemoryStore) -> int:
    n = 0
    s = get_settings()
    # Only the fictional Demo State schemes by default; the prototype schemes need VAKRITI_LEGACY_SCHEMES_IN_MEMORY.
    wanted = None if s.legacy_schemes_in_memory else set(s.public_scheme_codes())
    for code, sc in load_schemes().items():
        if wanted is not None and code not in wanted:
            continue
        await memory.remember("scheme", code, {
            "version": sc.version, "name": sc.display_name, "state": sc.state, "coverage": sc.coverage,
            "required_documents": list(sc.required_documents),
            "rules": [{"id": r["id"], "text": r["text"]} for r in sc.rules],
        }, text=f"{sc.display_name} {code} scheme documents {' '.join(sc.required_documents)}", source=sc.version)
        n += 1
        for pkg, rate in sc.maps.get("packages", {}).items():
            await memory.remember("package", f"{code}:{pkg}", {"scheme": code, "package": pkg, "rate": rate},
                                  text=f"{pkg} package rate {code}", source=sc.version)
            n += 1
        for hosp in sc.lists.get("empanelled_hospitals", []):
            await memory.remember("hospital", f"{code}:{hosp}", {"scheme": code, "hospital": hosp},
                                  text=f"{hosp} empanelled hospital {code}", source=sc.version)
            n += 1
    for term, (meaning, hint) in GLOSSARY.items():
        await memory.remember("glossary", term, {"meaning": meaning, "normalise_to": hint},
                              text=f"{term} {meaning}", source="glossary_v1")
        n += 1
    return n
