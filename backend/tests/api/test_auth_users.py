"""Authentication, sessions, roles and permissions, audit log (USR-01..06, NFR security)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.shared.kernel.ids import set_clock, utcnow
from tests.conftest import ADMIN, EMPLOYEE, login

API = "/api/v1"


@pytest.mark.req("USR-01")
def test_login_wrong_password_is_generic(client):
    r = client.post(f"{API}/auth/login", json={"username": "admin", "password": "nope"})
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    unknown = client.post(f"{API}/auth/login", json={"username": "ghost", "password": "nope"})
    assert unknown.json()["code"] == r.json()["code"]


def test_unauthenticated_and_bad_token(client):
    assert client.get(f"{API}/me").status_code == 401
    assert client.get(f"{API}/me", headers={"Authorization": "Bearer junk"}).status_code == 401


@pytest.mark.req("USR-01")
def test_pin_login_and_refresh_rotation(client):
    r = client.post(f"{API}/auth/pin-login", json={"username": "asha", "pin": EMPLOYEE["pin"]})
    assert r.status_code == 200, r.text
    refresh = r.json()["refreshToken"]
    assert "retailos_refresh" in r.headers.get("set-cookie", "")
    r2 = client.post(f"{API}/auth/refresh", json={"refreshToken": refresh})
    assert r2.status_code == 200
    reuse = client.post(f"{API}/auth/refresh", json={"refreshToken": refresh})
    assert reuse.status_code == 401  # rotated tokens can't be replayed
    client.post(f"{API}/auth/logout", json={"refreshToken": r2.json()["refreshToken"]})
    assert client.post(f"{API}/auth/refresh", json={"refreshToken": r2.json()["refreshToken"]}).status_code == 401


@pytest.mark.req("USR-05")
def test_idle_timeout(client):
    r = client.post(f"{API}/auth/login", json={"username": "admin", "password": ADMIN["password"]})
    later = utcnow() + timedelta(minutes=30)
    set_clock(lambda: later)
    assert client.post(f"{API}/auth/refresh", json={"refreshToken": r.json()["refreshToken"]}).status_code == 401


def test_change_password(client, admin_h):
    bad = client.post(
        f"{API}/auth/change-password",
        headers=admin_h,
        json={"currentPassword": "wrong", "newPassword": "NewPass123"},
    )
    assert bad.status_code in (401, 403, 422)
    ok = client.post(
        f"{API}/auth/change-password",
        headers=admin_h,
        json={"currentPassword": ADMIN["password"], "newPassword": "NewPass123"},
    )
    assert ok.status_code == 204, ok.text
    assert client.post(f"{API}/auth/login", json={"username": "admin", "password": "NewPass123"}).status_code == 200


@pytest.mark.req("USR-02")
def test_employee_cannot_manage_users_or_settings(client, emp_h):
    assert client.get(f"{API}/users", headers=emp_h).status_code == 403
    assert client.get(f"{API}/settings/integrations/ai", headers=emp_h).status_code == 403
    assert client.get(f"{API}/audit-log", headers=emp_h).status_code == 403
    r = client.post(f"{API}/backups", headers=emp_h)
    assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"


@pytest.mark.req("USR-04")
def test_custom_role_and_user_lifecycle(client, admin_h):
    perms = client.get(f"{API}/permissions", headers=admin_h).json()
    assert "pos.bill" in perms
    role = client.post(
        f"{API}/roles",
        headers=admin_h,
        json={"name": "Cashier", "permissions": ["pos.bill"], "limits": {"maxDiscountPct": "5"}},
    )
    assert role.status_code == 201, role.text
    user = client.post(
        f"{API}/users",
        headers=admin_h,
        json={
            "username": "ravi",
            "fullName": "Ravi",
            "password": "Ravi12345",
            "pin": "4321",
            "roleId": role.json()["id"],
        },
    )
    assert user.status_code == 201, user.text
    dup = client.post(
        f"{API}/users",
        headers=admin_h,
        json={"username": "ravi", "fullName": "R2", "password": "Ravi12345", "roleId": role.json()["id"]},
    )
    assert dup.status_code == 409
    h = login(client, {"username": "ravi", "password": "Ravi12345"})
    assert client.get(f"{API}/reports/dashboard", headers=h).status_code == 403
    client.patch(f"{API}/users/{user.json()['id']}", headers=admin_h, json={"isActive": False})
    assert client.post(f"{API}/auth/login", json={"username": "ravi", "password": "Ravi12345"}).status_code == 401


@pytest.mark.req("USR-06")
def test_audit_log_records_and_masks(client, admin_h):
    client.post(f"{API}/customers", headers=admin_h, json={"name": "Meera", "mobile": "9811111111"})
    page = client.get(f"{API}/audit-log?limit=5", headers=admin_h)
    assert page.status_code == 200
    items = page.json()["items"]
    assert any(i["entity"] == "customer" for i in items)
    assert "9811111111" not in page.text


def test_validation_problem_details(client, admin_h):
    r = client.post(f"{API}/invoices/not-a-uuid/lines", headers=admin_h, json={"qty": "-1"})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "VALIDATION_FAILED" and body["errors"]
    assert "traceId" in body or "trace_id" in body or "instance" in body
