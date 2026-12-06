"""real Tamil Nadu districts in place of North/South District

Revision ID: 0003_tn_districts
Revises: 0002_vakriti2
Create Date: 2026-12-06

Renames the two staff-scoping districts and their CSC centres (ids unchanged: they are in issued tokens), and
rewrites the district list and question inside stored YAML-sourced scheme versions, which the registry never
overwrites from YAML on its own.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.rules.districts import ASK, DISTRICTS

revision: str = "0003_tn_districts"
down_revision: str | None = "0002_vakriti2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAMES = {"D-NORTH": ("North District", "Chennai"), "D-SOUTH": ("South District", "Chengalpattu")}
CENTRES = {"CSC-N-001": ("North Market e-Sevai", "T. Nagar e-Sevai"),
           "CSC-S-001": ("South Bus Stand e-Sevai", "Chengalpattu Bus Stand e-Sevai")}
OLD_ASK = {"en": "Which district do you live in: North District or South District?",
           "ta": "நீங்கள் எந்த மாவட்டம்: வடக்கு மாவட்டம் அல்லது தெற்கு மாவட்டம்?",
           "hi": "आप किस ज़िले में रहते हैं: उत्तर ज़िला या दक्षिण ज़िला?"}

districts = sa.table("districts", sa.column("id", sa.String), sa.column("name", sa.String))
centres = sa.table("csc_centres", sa.column("id", sa.String), sa.column("name", sa.String))
versions = sa.table("scheme_versions", sa.column("id", sa.String), sa.column("code", sa.String),
                    sa.column("source", sa.String), sa.column("body", sa.JSON))


def _rename(table: sa.Table, names: dict[str, tuple[str, str]], new: bool) -> None:
    for rid, (old_name, new_name) in names.items():
        op.execute(table.update().where(table.c.id == rid).values(name=new_name if new else old_name))


def _rewrite_bodies(district_list: list[str], ask: dict[str, str]) -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.select(versions.c.id, versions.c.body).where(
        versions.c.source == "yaml", versions.c.code.in_(["DHAS", "DEP", "DIC"]))).all()
    for rid, body in rows:
        body = dict(body or {})
        if "districts" not in (body.get("lists") or {}):
            continue
        body["lists"] = {**body["lists"], "districts": list(district_list)}
        body["fields"] = [{**f, "ask": dict(ask)} if f.get("key") == "district" else f for f in body.get("fields", [])]
        conn.execute(versions.update().where(versions.c.id == rid).values(body=body))


def upgrade() -> None:
    _rename(districts, NAMES, new=True)
    _rename(centres, CENTRES, new=True)
    _rewrite_bodies(DISTRICTS, ASK)


def downgrade() -> None:
    _rename(districts, NAMES, new=False)
    _rename(centres, CENTRES, new=False)
    _rewrite_bodies(["North District", "South District"], OLD_ASK)
