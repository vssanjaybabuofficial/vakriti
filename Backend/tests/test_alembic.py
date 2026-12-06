"""M2: Alembic upgrade on an empty SQLite DB matches the models; a prototype DB is upgraded in place."""
import asyncio
import sqlite3
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from app.store.models import Base
from app.store.repo import Repo

ROOT = Path(__file__).resolve().parents[1]


def _cfg(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["skip_logging"] = True
    return cfg


async def test_upgrade_head_on_empty_sqlite(tmp_path):
    db = tmp_path / "empty.db"
    await asyncio.to_thread(command.upgrade, _cfg(f"sqlite+aiosqlite:///{db}"), "head")
    con = sqlite3.connect(db)
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert {"cases", "audit_events", "users", "clients", "conversations", "messages", "documents", "portal_links",
            "portal_drafts", "proposals", "hitl_requests", "scheme_versions", "policies", "policy_chunks",
            "whatsapp_imports", "flags", "account_blocks", "usage_counters", "devices", "notifications",
            "jobs", "consents", "fact_sources", "districts", "csc_centres", "alembic_version"} <= tables
    assert con.execute("select version_num from alembic_version").fetchone()[0] == "0003_tn_districts"
    assert {r[0] for r in con.execute("select id from districts")} == {"D-NORTH", "D-SOUTH"}
    assert con.execute("select district_id from csc_centres where id='CSC-N-001'").fetchone()[0] == "D-NORTH"
    con.close()
    # the migrated schema is exactly what the models describe (no drift)
    engine = create_engine(f"sqlite:///{db}")
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": False}), Base.metadata)
    engine.dispose()
    assert diff == [], diff


async def test_prototype_db_is_upgraded_in_place(tmp_path):
    db = tmp_path / "proto.db"
    await asyncio.to_thread(command.upgrade, _cfg(f"sqlite+aiosqlite:///{db}"), "0001_baseline")
    con = sqlite3.connect(db)
    con.execute("drop table alembic_version")  # prototype DBs were made by create_all, never stamped
    con.execute("insert into cases (id, csc_id, status, language, facts, documents, created_at, updated_at) "
                "values ('C123456', 'CSC-001', 'intake', 'ta', '{}', '{}', '2026-01-01', '2026-01-01')")
    con.commit()
    con.close()
    repo = Repo(f"sqlite+aiosqlite:///{db}")
    await repo.init()
    case = await repo.get_case("C123456")
    assert case is not None and case.client_id is None and case.status == "intake"
    await repo.append_subject("user", "U1", "dev_login", "citizen", {"role": "citizen"})  # case_id NULL is allowed
    assert await repo.verify_subject_chain("user", "U1")
    await repo.close()

