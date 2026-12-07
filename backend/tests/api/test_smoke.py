from __future__ import annotations

from tests.conftest import make_product


def test_health_and_login(client, admin_h):
    assert client.get("/api/v1/health").json() == {"status": "ok"}
    me = client.get("/api/v1/me", headers=admin_h)
    assert me.status_code == 200, me.text


def test_make_product(db, admin):
    variants = make_product(db, admin)
    assert len(variants) == 2
    print([v.item_code for v in variants])
