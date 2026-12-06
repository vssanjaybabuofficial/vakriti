"""Document vault: GCS (CMEK-encrypted bucket) in prod, local folder in dev."""
from __future__ import annotations

from pathlib import Path

from app.config import get_settings


class Vault:
    def __init__(self, bucket: str | None = None, local_dir: str = "vault"):
        self.bucket_name = bucket if bucket is not None else get_settings().doc_vault_bucket
        self.local = Path(local_dir)
        self._bucket = None
        if self.bucket_name:
            from google.cloud import storage  # type: ignore[import-not-found]

            self._bucket = storage.Client().bucket(self.bucket_name)

    def put(self, key: str, data: bytes, content_type: str) -> str:
        if self._bucket is not None:
            blob = self._bucket.blob(key)
            blob.upload_from_string(data, content_type=content_type)
            return f"gs://{self.bucket_name}/{key}"
        path = self.local / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)

    def get(self, uri: str) -> bytes:
        if uri.startswith("gs://") and self._bucket is not None:
            return self._bucket.blob(uri.split("/", 3)[3]).download_as_bytes()
        return Path(uri).read_bytes()

    def delete(self, uri: str) -> None:
        """Remove a stored object (retention sweep, data deletion). Missing objects are ignored."""
        if uri.startswith("gs://") and self._bucket is not None:
            blob = self._bucket.blob(uri.split("/", 3)[3])
            if blob.exists():
                blob.delete()
            return
        Path(uri).unlink(missing_ok=True)
