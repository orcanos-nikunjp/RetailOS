"""Password sign-in through Neon Auth (ADR 0012): accounts, token checks, linking, first-login change (USR-01, USR-04).

Neon Auth is replaced by FakeIdentity, which signs real Ed25519 JWTs; no test reaches the network.
"""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.modules.users.application import services as user_services
from app.modules.users.infrastructure.models import AuditLog, User
from tests.conftest import EMPLOYEE, login
from tests.fake_identity import FakeIdentity

API = "/api/v1"
pytestmark = pytest.mark.req("USR-04")


@pytest.fixture
def neon(admin_h) -> FakeIdentity:
    """Admin signs in locally first (the seed is local), then the server switches to Neon Auth."""
    fake = FakeIdentity()
    user_services.set_identity(fake)
    return fake


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _employee_role(client, admin_h) -> str:
    return next(r["id"] for r in client.get(f"{API}/roles", headers=admin_h).json() if r["name"] == "Employee")


def _create(client, admin_h, **extra):
    body = {"username": "ravi", "fullName": "Ravi", "password": "Ravi12345", "roleId": _employee_role(client, admin_h)}
    return client.post(f"{API}/users", headers=admin_h, json={**body, **extra})


def test_auth_config_reports_the_provider(client, neon):
    assert client.get(f"{API}/auth/config").json()["provider"] == "neon_auth"
    user_services.set_identity(None)
    assert client.get(f"{API}/auth/config").json() == {"provider": "local", "neonAuthUrl": None}


@pytest.mark.req("USR-01")
def test_admin_creates_user_with_sign_in_account(client, admin_h, neon, db):
    r = _create(client, admin_h, email="Ravi@Shop.test")
    assert r.status_code == 201, r.text
    assert r.json()["email"] == "ravi@shop.test"
    user = db.query(User).filter_by(username="ravi").one()
    assert user.auth_user_id == neon.accounts["ravi@shop.test"][0]
    assert user.password_hash is None  # the password lives only in Neon Auth
    assert user.must_change_password


def test_email_is_required_with_neon_auth(client, admin_h, neon):
    r = _create(client, admin_h)
    assert r.status_code == 422
    assert r.json()["code"] == "EMAIL_REQUIRED"
    assert _create(client, admin_h, email="not-an-email").json()["code"] == "INVALID_EMAIL"


def test_sign_in_session_audit_and_api_access(client, admin_h, neon, db):
    _create(client, admin_h, email="ravi@shop.test")
    token = neon.sign_in("ravi@shop.test", "Ravi12345")
    r = client.post(f"{API}/auth/session", headers=_bearer(token))
    assert r.status_code == 200, r.text
    assert r.json()["username"] == "ravi"
    assert r.json()["mustChangePassword"] is True
    assert "pos.bill" in r.json()["permissions"]
    login_rows = db.query(AuditLog).filter_by(action="login", username="ravi").all()
    assert [row.after for row in login_rows] == [{"via": "neon_auth"}]
    me = client.get(f"{API}/me", headers=_bearer(token))
    assert me.status_code == 200
    assert me.json()["username"] == "ravi"
    # Server-side permissions still apply to Neon Auth users.
    assert client.get(f"{API}/users", headers=_bearer(token)).status_code == 403


def test_first_login_password_change_clears_flag(client, admin_h, neon):
    _create(client, admin_h, email="ravi@shop.test")
    h = _bearer(neon.sign_in("ravi@shop.test", "Ravi12345"))
    assert client.post(f"{API}/auth/password-changed", headers=h).status_code == 204
    assert client.get(f"{API}/me", headers=h).json()["mustChangePassword"] is False


@pytest.mark.parametrize("case", ["wrong_key", "expired", "unlinked"])
def test_rejected_tokens(client, admin_h, neon, case):
    _create(client, admin_h, email="ravi@shop.test")
    uid = neon.accounts["ravi@shop.test"][0]
    token = {
        "wrong_key": neon.token(uid, key=Ed25519PrivateKey.generate()),
        "expired": neon.token(uid, minutes=-1),
        "unlinked": neon.token("someone-else"),
    }[case]
    r = client.get(f"{API}/me", headers=_bearer(token))
    assert r.status_code == 401
    assert r.json()["code"] == ("USER_NOT_LINKED" if case == "unlinked" else "TOKEN_INVALID")


def test_deactivated_user_is_refused(client, admin_h, neon):
    user_id = _create(client, admin_h, email="ravi@shop.test").json()["id"]
    token = neon.sign_in("ravi@shop.test", "Ravi12345")
    client.patch(f"{API}/users/{user_id}", headers=admin_h, json={"isActive": False})
    r = client.get(f"{API}/me", headers=_bearer(token))
    assert r.status_code == 401
    assert r.json()["code"] == "USER_INACTIVE"


def test_local_password_login_is_closed(client, neon):
    r = client.post(f"{API}/auth/login", json={"username": "asha", "password": EMPLOYEE["password"]})
    assert r.status_code == 400
    assert r.json()["code"] == "PASSWORD_LOGIN_MOVED"


def test_pin_switch_still_works_on_the_counter(client, neon):
    r = client.post(f"{API}/auth/pin-login", json={"username": "asha", "pin": EMPLOYEE["pin"]})
    assert r.status_code == 200, r.text
    assert client.get(f"{API}/me", headers=_bearer(r.json()["accessToken"])).status_code == 200


def test_existing_user_is_linked_by_setting_email_and_password(client, admin_h, neon, db):
    asha = db.query(User).filter_by(username="asha").one()
    r = client.patch(
        f"{API}/users/{asha.id}", headers=admin_h, json={"email": "asha@shop.test", "password": "Temp12345"}
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    asha = db.query(User).filter_by(username="asha").one()
    assert asha.auth_user_id == neon.accounts["asha@shop.test"][0]
    assert asha.password_hash is None
    assert client.get(f"{API}/me", headers=_bearer(neon.sign_in("asha@shop.test", "Temp12345"))).status_code == 200
    # Once linked, the email is the sign-in and passwords are reset by the user, not set by the admin.
    again = client.patch(f"{API}/users/{asha.id}", headers=admin_h, json={"password": "Other12345"})
    assert again.json()["code"] == "PASSWORD_RESET_SELF_SERVICE"
    moved = client.patch(f"{API}/users/{asha.id}", headers=admin_h, json={"email": "new@shop.test"})
    assert moved.json()["code"] == "EMAIL_LOCKED"


def test_duplicate_email_is_refused(client, admin_h, neon):
    assert _create(client, admin_h, email="ravi@shop.test").status_code == 201
    r = _create(client, admin_h, username="ravi2", email="ravi@shop.test")
    assert r.status_code == 409
    assert r.json()["code"] == "EMAIL_TAKEN"


def test_local_mode_keeps_passwords(client, admin_h, db):
    """Offline shop installs (no NEON_AUTH_BASE_URL) keep RetailOS passwords; email is optional."""
    assert _create(client, admin_h, email="ravi@shop.test").status_code == 201
    assert db.query(User).filter_by(username="ravi").one().password_hash
    assert login(client, {"username": "ravi", "password": "Ravi12345"})
