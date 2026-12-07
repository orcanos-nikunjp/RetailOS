"""Neon wiring: connection-string selection and the S3 (Neon Object Storage) adapter, without the network."""

from __future__ import annotations

import pytest

from app.shared.config.settings import AppSettings
from app.shared.storage import S3FileStorage


@pytest.fixture
def env(monkeypatch):
    for name in ("RETAILOS_DATABASE_URL", "RETAILOS_DATABASE_URL_DIRECT", "DATABASE_URL", "DATABASE_URL_UNPOOLED"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_neon_urls_pooled_for_app_direct_for_migrations(env):
    env.setenv("DATABASE_URL", "postgresql://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require")
    env.setenv("DATABASE_URL_UNPOOLED", "postgresql://u:p@ep-x.neon.tech/neondb?sslmode=require")
    s = AppSettings()
    assert s.database_url == "postgresql+psycopg://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require"
    assert s.database_url_direct == "postgresql+psycopg://u:p@ep-x.neon.tech/neondb?sslmode=require"


def test_explicit_retailos_url_wins_and_is_used_for_both(env):
    env.setenv("RETAILOS_DATABASE_URL", "postgres://a:b@host/db")
    env.setenv("DATABASE_URL", "postgresql://u:p@ep-x-pooler.neon.tech/neondb")
    env.setenv("DATABASE_URL_UNPOOLED", "postgresql://u:p@ep-x.neon.tech/neondb")
    s = AppSettings()
    assert s.database_url == s.database_url_direct == "postgresql+psycopg://a:b@host/db"


class _NoSuchKey(Exception):
    pass


class _FakeS3:
    """Records calls the way boto3's S3 client takes them."""

    class exceptions:
        NoSuchKey = _NoSuchKey

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, Bucket, Key, Body):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise _NoSuchKey(Key)

        class _Body:
            def __init__(self, data: bytes) -> None:
                self.data = data

            def read(self) -> bytes:
                return self.data

        return {"Body": _Body(self.objects[(Bucket, Key)])}

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)

    def head_object(self, Bucket, Key):
        from botocore.exceptions import ClientError

        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")


def test_s3_storage_round_trip_and_key_safety():
    s3 = _FakeS3()
    store = S3FileStorage("uploads", client=s3)
    store.save("products/a.jpg", b"img")
    assert s3.objects == {("uploads", "products/a.jpg"): b"img"}
    assert store.load("products/a.jpg") == b"img"
    assert store.exists("products/a.jpg")
    store.delete("products/a.jpg")
    assert not store.exists("products/a.jpg")
    with pytest.raises(FileNotFoundError):
        store.load("products/a.jpg")
    with pytest.raises(ValueError):
        store.save("../etc/passwd", b"x")
