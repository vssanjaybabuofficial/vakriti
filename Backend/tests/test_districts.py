"""Real Tamil Nadu districts: one list everywhere, spoken spellings understood, old databases renamed."""
import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.assistant.cases import normalize
from app.rules.districts import DISTRICTS, find_district
from app.rules.registry import SchemeRegistry, yaml_bodies

ROOT = Path(__file__).resolve().parents[1]


def test_every_scheme_and_the_portal_use_the_same_38_districts():
    assert len(DISTRICTS) == 38 and {"Chennai", "Chengalpattu", "Madurai"} <= set(DISTRICTS)
    for code in ("DHAS", "DEP", "DIC"):
        assert yaml_bodies()[code]["lists"]["districts"] == DISTRICTS, code
    portal = (ROOT.parent / "Portal" / "portal" / "forms.py").read_text()
    assert all(f'"{d}"' in portal for d in DISTRICTS) and "North District" not in portal


@pytest.mark.parametrize("said, district", [
    ("Chennai", "Chennai"), ("Naan Chengalpattu-la irukken", "Chengalpattu"), ("Trichy", "Tiruchirappalli"),
    ("ooty pakkam", "Nilgiris"), ("சென்னை மாவட்டம்", "Chennai"), ("திருச்சி", "Tiruchirappalli"),
    ("मैं चेन्नई में रहता हूँ", "Chennai"), ("North District", None), ("we have a small shop", None),
])
def test_spoken_district_names_map_to_the_canonical_name(said, district):
    assert find_district(said) == district


def test_the_district_field_normalises_aliases_and_refuses_the_old_names():
    dhas = SchemeRegistry().active("DHAS")
    assert normalize(dhas, "district", "chennai district") == ("Chennai", None)
    assert normalize(dhas, "district", "Madras")[0] == "Chennai"
    assert normalize(dhas, "district", "North District")[0] is None


def _cfg(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["skip_logging"] = True
    return cfg


async def test_migration_renames_old_districts_and_stored_scheme_versions(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    await asyncio.to_thread(command.upgrade, _cfg(url), "0002_vakriti2")
    old = yaml_bodies()["DHAS"]
    old = {**old, "lists": {**old["lists"], "districts": ["North District", "South District"]}}
    con = sqlite3.connect(db)
    con.execute("insert into scheme_versions (id, code, version, status, body, source, created_at) "
                "values ('SV1', 'DHAS', 'old', 'active', ?, 'yaml', '2026-01-01')", (json.dumps(old),))
    con.commit()
    con.close()
    await asyncio.to_thread(command.upgrade, _cfg(url), "head")
    con = sqlite3.connect(db)
    assert dict(con.execute("select id, name from districts")) == {"D-NORTH": "Chennai", "D-SOUTH": "Chengalpattu"}
    assert con.execute("select name from csc_centres where id='CSC-N-001'").fetchone()[0] == "T. Nagar e-Sevai"
    body = json.loads(con.execute("select body from scheme_versions where id='SV1'").fetchone()[0])
    con.close()
    assert body["lists"]["districts"] == DISTRICTS
    ask = next(f["ask"] for f in body["fields"] if f["key"] == "district")
    assert "Chennai" in ask["en"] and "சென்னை" in ask["ta"]
