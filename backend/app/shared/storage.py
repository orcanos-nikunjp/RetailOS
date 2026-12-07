"""FileStorage port (photos, invoice PDFs, logos): local disk, or S3 for Neon Object Storage."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Protocol

from app.shared.config.settings import get_settings

SAFE_KEY = re.compile(r"^[A-Za-z0-9/_.-]{1,200}$")


class FileStorage(Protocol):
    def save(self, key: str, data: bytes) -> None: ...
    def load(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...


class LocalFileStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        if not SAFE_KEY.match(key) or ".." in key:
            raise ValueError("Unsafe storage key")
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("Unsafe storage key")
        return path

    def save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def load(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        return self._path(key).exists()


def _check_key(key: str) -> str:
    if not SAFE_KEY.match(key) or ".." in key:
        raise ValueError("Unsafe storage key")
    return key


class S3FileStorage:
    """Neon Object Storage (S3-compatible). Credentials, endpoint and region come from the AWS_* variables that
    `neon env pull` writes and Neon injects. Files then survive restarts and branch with the database."""

    def __init__(self, bucket: str, client: Any | None = None) -> None:
        if client is None:
            import boto3
            from botocore.config import Config

            # Neon requires path-style addressing and SigV4.
            client = boto3.client("s3", config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"))
        self.bucket = bucket
        self.client = client

    def save(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=_check_key(key), Body=data)

    def load(self, key: str) -> bytes:
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=_check_key(key))
        except self.client.exceptions.NoSuchKey as exc:
            raise FileNotFoundError(key) from exc
        body: bytes = obj["Body"].read()
        return body

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=_check_key(key))

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=_check_key(key))
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise
        return True


_storage: FileStorage | None = None


def get_storage() -> FileStorage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = S3FileStorage(s.storage_bucket) if s.uses_object_storage else LocalFileStorage(s.data_dir / "files")
    return _storage


def set_storage(storage: FileStorage | None) -> None:
    global _storage
    _storage = storage
