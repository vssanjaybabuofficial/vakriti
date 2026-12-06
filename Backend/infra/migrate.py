"""Database migrations: enable pgvector (Postgres only, best effort), then `alembic upgrade head`.

Cloud: run by deploy.sh as the Cloud Run Job `vakriti-migrate` (backend image, VAKRITI_SECRETS_BACKEND=gcp), so the
database URL comes from the `db-url` secret. Locally: cd Backend && uv run python infra/migrate.py
(uses VAKRITI_DATABASE_URL, default sqlite+aiosqlite:///./vakriti.db).
"""
from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # Backend/
sys.path.insert(0, str(ROOT))

log = logging.getLogger("migrate")


async def enable_pgvector(url: str) -> None:
    """Cloud SQL Postgres ships the `vector` extension; the app user (cloudsqlsuperuser) may create it."""
    if not url.startswith("postgresql"):
        return
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        log.info("pgvector extension is enabled")
    except Exception as exc:  # noqa: BLE001 - optional today: embeddings are stored as JSON
        log.warning("could not enable pgvector (%s); continuing", type(exc).__name__)
    finally:
        await engine.dispose()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings

    url = get_settings().database_url_resolved()
    asyncio.run(enable_pgvector(url))
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["skip_logging"] = True
    command.upgrade(cfg, "head")
    log.info("database is at the latest migration")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
