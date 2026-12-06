"""Upload storage. Local folder when PORTAL_BUCKET is empty; Cloud Storage adapter otherwise."""

from __future__ import annotations

import asyncio
import secrets
from pathlib import Path

from .settings import Settings


class LocalStorage:
    def __init__(self, root: str) -> None:
        self.root = Path(root)

    def _write(self, key: str, content: bytes) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    async def save(self, draft_ref: str, field: str, content: bytes, ext: str) -> str:
        key = f"{draft_ref}/{field}-{secrets.token_hex(6)}.{ext}"
        await asyncio.to_thread(self._write, key, content)
        return key


class GcsStorage:
    """ADAPTER (cloud): stores uploads in PORTAL_BUCKET. Needs the optional `google-cloud-storage` package.
    TODO(deploy): install google-cloud-storage and grant the portal SA objectCreator on the bucket."""

    def __init__(self, bucket: str) -> None:
        self.bucket_name = bucket

    async def save(self, draft_ref: str, field: str, content: bytes, ext: str) -> str:
        from google.cloud import storage  # type: ignore[import-not-found]  # noqa: PLC0415 - optional

        key = f"{draft_ref}/{field}-{secrets.token_hex(6)}.{ext}"

        def _upload() -> None:
            storage.Client().bucket(self.bucket_name).blob(key).upload_from_string(content)

        await asyncio.to_thread(_upload)
        return key


def make_storage(settings: Settings) -> LocalStorage | GcsStorage:
    return GcsStorage(settings.bucket) if settings.bucket else LocalStorage(settings.upload_dir)
