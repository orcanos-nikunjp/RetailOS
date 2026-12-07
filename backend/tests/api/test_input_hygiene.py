"""Found by the Schemathesis contract test: NUL characters reached PostgreSQL and caused a 500."""

from __future__ import annotations


def test_nul_in_query_is_a_validation_problem(client, admin_h):
    r = client.get("/api/v1/stock-movements?limit=2&type=%00", headers=admin_h)
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "VALIDATION_FAILED"


def test_nul_in_json_body_is_a_validation_problem(client, admin_h):
    r = client.post("/api/v1/customers", json={"name": "A\u0000B", "mobile": "9876500000"}, headers=admin_h)
    assert r.status_code == 422
    assert r.json()["code"] == "VALIDATION_FAILED"


def test_normal_requests_still_work(client, admin_h):
    assert client.get("/api/v1/stock-movements?limit=2", headers=admin_h).status_code == 200
