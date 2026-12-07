"""Single-container hosting (Render + Neon): database URL forms, host-generated secrets, serving the web app."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.shared.api import problems
from app.shared.auth import security
from app.shared.config import settings as config


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
        ("postgresql://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ],
)
def test_hosted_database_urls_use_psycopg(monkeypatch, given, expected):
    monkeypatch.setenv("RETAILOS_DATABASE_URL", given)
    assert config.AppSettings().database_url == expected


def _fernet_with(monkeypatch, key: str):
    monkeypatch.setattr(security, "get_settings", lambda: type("S", (), {"secret_key": key})())
    security._fernet.cache_clear()
    try:
        return security._fernet()
    finally:
        security._fernet.cache_clear()


def test_host_generated_secret_derives_a_stable_key(monkeypatch):
    secret = "Zq3+/generated-by-the-host-0123456789=="  # not urlsafe base64 of 32 bytes
    a, b = _fernet_with(monkeypatch, secret), _fernet_with(monkeypatch, secret)
    assert b.decrypt(a.encrypt(b"token")) == b"token"


def test_short_secret_is_refused(monkeypatch):
    with pytest.raises(RuntimeError, match="32"):
        _fernet_with(monkeypatch, "too-short")


@pytest.fixture
def web_client(tmp_path: Path) -> TestClient:
    from app.main import serve_web

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>app</html>", encoding="utf-8")
    (tmp_path / "assets" / "app-1a2b.js").write_text("js", encoding="utf-8")
    (tmp_path.parent / "secret.txt").write_text("no", encoding="utf-8")
    app = FastAPI()
    problems.install(app)
    serve_web(app, tmp_path)
    return TestClient(app)


def test_serves_assets_and_falls_back_to_index_for_client_routes(web_client):
    asset = web_client.get("/assets/app-1a2b.js")
    assert asset.text == "js" and "immutable" in asset.headers["cache-control"]
    for path in ("/", "/pos", "/products/123"):
        page = web_client.get(path)
        assert page.status_code == 200 and page.text == "<html>app</html>"
        assert page.headers["cache-control"] == "no-cache"


def test_unknown_api_paths_are_problems_not_the_web_app(web_client):
    r = web_client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")


def test_no_path_traversal(web_client):
    assert web_client.get("/..%2Fsecret.txt").text == "<html>app</html>"
