"""Scheme registry: versioned schemes stored in `scheme_versions`, seeded from the YAML files.

- Only the public (fictional Demo State) schemes are offered to new user-facing flows (VAKRITI_PUBLIC_SCHEMES).
- Each case pins `scheme_version`, so a published policy change never alters a case already in progress.
- Without a database (unit tests, scripts) it falls back to the YAML files on disk.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select, update

from app.rules.engine import SCHEME_DIR, Scheme, load_scheme_file, scheme_from_dict
from app.store.models import utcnow

log = logging.getLogger(__name__)


def yaml_bodies() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(SCHEME_DIR.glob("*.yaml")):
        raw = load_scheme_file(path)
        out[raw["scheme"]] = raw
    return out


def public_view(s: Scheme) -> dict[str, Any]:
    """GET /api/schemes item (contract section 5)."""
    names = {lang: s.name(lang) for lang in ("en", "ta", "hi")}
    return {
        "code": s.code, "version": s.version, "kind": s.kind, "display_name": names, "fee": s.fee,
        "fields": [{"key": f["key"], "type": f.get("type", "string"), "required": bool(f.get("required", False)),
                    "label": {lang: s.label(f["key"], lang) for lang in ("en", "ta", "hi")}}
                   for f in s.fields if not f.get("hidden")],
        "documents": [{"type": d["type"], "required": bool(d.get("required", True)),
                       "label": {lang: s.label(d["type"], lang) for lang in ("en", "ta", "hi")}}
                      for d in s.documents],
    }


class SchemeRegistry:
    def __init__(self, repo: Any = None, public_codes: list[str] | None = None) -> None:
        self.repo = repo
        self.public_codes = public_codes or ["DHAS", "DEP", "DIC"]
        self._active: dict[str, Scheme] = {}
        self._versions: dict[tuple[str, str], Scheme] = {}
        self._yaml_loaded = False

    def bind(self, repo: Any, public_codes: list[str] | None = None) -> None:
        self.repo = repo
        if public_codes:
            self.public_codes = public_codes
        self._active.clear()
        self._versions.clear()
        self._yaml_loaded = False

    # ------------------------------------------------------------------ loading
    def _load_yaml(self) -> None:
        if self._yaml_loaded:
            return
        for code, raw in yaml_bodies().items():
            if code not in self.public_codes:  # real-scheme prototype YAMLs stay with the prototype rule engine
                continue
            sc = scheme_from_dict(raw)
            self._versions[(code, sc.version)] = sc
            self._active.setdefault(code, sc)
        self._yaml_loaded = True

    async def seed(self) -> int:
        """Insert each public YAML scheme version that the DB does not have yet; activate it if the code has
        no active version. Never overwrites a published (DB) version."""
        from app.store.entities import SchemeVersion

        if self.repo is None:
            return 0
        added = 0
        bodies = yaml_bodies()
        async with self.repo.sessions() as s:
            for code in self.public_codes:
                raw = bodies.get(code)
                if raw is None:
                    continue
                exists = (await s.execute(select(SchemeVersion).where(
                    SchemeVersion.code == code, SchemeVersion.version == raw["version"]))).scalar()
                if exists is None:
                    has_active = (await s.execute(select(SchemeVersion.id).where(
                        SchemeVersion.code == code, SchemeVersion.status == "active"))).first()
                    s.add(SchemeVersion(code=code, version=raw["version"], body=raw, source="yaml",
                                        status="retired" if has_active else "active",
                                        activated_at=None if has_active else utcnow()))
                    added += 1
            await s.commit()
        await self.load()
        return added

    async def load(self) -> None:
        from app.store.entities import SchemeVersion

        self._load_yaml()
        if self.repo is None:
            return
        async with self.repo.sessions() as s:
            rows = (await s.execute(select(SchemeVersion))).scalars().all()
        for r in rows:
            sc = scheme_from_dict(r.body)
            self._versions[(r.code, r.version)] = sc
            if r.status == "active":
                self._active[r.code] = sc

    # ------------------------------------------------------------------ access
    def active(self, code: str) -> Scheme:
        self._load_yaml()
        code = code.upper()
        if code not in self._active:
            raise KeyError(f"unknown scheme {code!r}")
        return self._active[code]

    def get(self, code: str, version: str | None = None) -> Scheme:
        """The pinned version when given; KeyError when this process does not know it (never silently the active
        version: call `await load()` first, as the worker does before every job). No version: the active one."""
        self._load_yaml()
        if version:
            if (code.upper(), version) in self._versions:
                return self._versions[(code.upper(), version)]
            raise KeyError(f"unknown scheme version {code.upper()} {version}")
        return self.active(code)

    async def get_pinned(self, code: str, version: str | None = None) -> Scheme:
        """`get`, reloading from the database once when the pinned version was published by another process."""
        try:
            return self.get(code, version)
        except KeyError:
            await self.load()
            return self.get(code, version)

    def public(self) -> list[Scheme]:
        self._load_yaml()
        return [self._active[c] for c in self.public_codes if c in self._active]

    def is_public(self, code: str | None) -> bool:
        return bool(code) and code.upper() in self.public_codes

    async def versions(self, code: str) -> list[dict[str, Any]]:
        from app.store.entities import SchemeVersion

        if self.repo is None:
            return [{"version": v, "status": "active"} for (c, v) in self._versions if c == code]
        async with self.repo.sessions() as s:
            rows = (await s.execute(select(SchemeVersion).where(SchemeVersion.code == code)
                                    .order_by(SchemeVersion.created_at))).scalars().all()
        return [{"version": r.version, "status": r.status, "source": r.source,
                 "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]

    async def activate(self, code: str, version: str, actor_user_id: str | None = None) -> Scheme:
        """Publish or roll back: make `version` the only active version of `code`."""
        from app.store.entities import SchemeVersion

        async with self.repo.sessions() as s:
            row = (await s.execute(select(SchemeVersion).where(
                SchemeVersion.code == code, SchemeVersion.version == version))).scalar()
            if row is None:
                raise KeyError(f"{code} {version} not found")
            await s.execute(update(SchemeVersion).where(SchemeVersion.code == code, SchemeVersion.status == "active")
                            .values(status="retired"))
            row.status, row.activated_at = "active", utcnow()
            await s.commit()
        await self.load()
        await self.repo.append_subject("scheme", code, "scheme_version_activated", "officer",
                                       {"version": version}, actor_user_id=actor_user_id)
        return self.active(code)


registry = SchemeRegistry()
