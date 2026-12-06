"""Create (or re-link) the first platform_admin. Staff accounts must exist before they can sign in, and every other
staff account is created from the web app by an admin or officer, so this is needed exactly once per deployment.

Cloud (after deploy.sh; runs in the vakriti-migrate job, so it uses the db-url secret and the vakriti-api account):
  gcloud run jobs execute vakriti-migrate --region=asia-south1 --wait \
      --args=infra/create_admin.py,--email=you@example.org
Locally (dev auth, no Firebase):  cd Backend && uv run python infra/create_admin.py --email you@example.org

In firebase auth mode it also creates the Firebase user (no password) with the custom claim role=platform_admin.
The person then sets a password with "Reset password" in the Firebase console (Authentication > Users) and enrols
SMS multi-factor on first sign-in. Safe to run again: an existing account is promoted to platform_admin.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # Backend/
sys.path.insert(0, str(ROOT))

log = logging.getLogger("create_admin")


async def run(email: str, name: str | None) -> int:
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.config import get_settings
    from app.store.entities import User

    s = get_settings()
    email = email.strip().lower()
    if "@" not in email or len(email) > 254:
        log.error("a valid email address is required")
        return 2
    engine = create_async_engine(s.database_url_resolved())
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as db:
            row = (await db.execute(select(User).where(User.email == email))).scalar()
            if row is None:
                row = User(role="platform_admin", email=email, name=(name or "").strip()[:128] or None,
                           status="active", created_by="create_admin")
                db.add(row)
                log.info("created platform_admin %s", email)
            else:
                row.role, row.status = "platform_admin", "active"
                log.info("promoted existing account %s to platform_admin", email)
            await db.commit()
            if s.auth_mode_resolved() == "firebase":
                from app.auth.firebase import create_staff_user

                row.firebase_uid = await create_staff_user(email, row.name, {"role": "platform_admin"})
                await db.commit()
                log.info("Firebase user ready with role=platform_admin: set a password in the Firebase console")
    finally:
        await engine.dispose()
    return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--email", required=True)
    p.add_argument("--name", default=None)
    a = p.parse_args()
    return asyncio.run(run(a.email, a.name))


if __name__ == "__main__":
    raise SystemExit(main())
