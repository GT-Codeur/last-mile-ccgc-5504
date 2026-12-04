"""Unit tests of /auth/login and /auth/me (SQLite in memory)."""
import jwt
import pytest

from app import security


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


# ---------- Login ----------
def test_login_returns_a_bearer_token(register, login):
    uid = register().json()["id"]
    r = login()
    assert r.status_code == 200
    assert r.json()["token_type"] == "bearer"
    claims = security.decode_access_token(r.json()["access_token"])
    assert claims["sub"] == str(uid) and claims["email"] == "alice@example.com"


def test_login_email_is_case_insensitive(register, login):
    register()
    assert login(email="ALICE@Example.com").status_code == 200


@pytest.mark.parametrize("email,password", [
    ("alice@example.com", "wrong-password"),
    ("nobody@example.com", "password123"),
])
def test_bad_credentials_give_the_same_401(register, login, email, password):
    """Same answer for a wrong password and an unknown email: no user enumeration."""
    register()
    r = login(email, password)
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid email or password"


@pytest.mark.parametrize("corrupted_hash", ["zz$zz", "abc$def", "", "no-dollar-sign"])
def test_login_with_corrupted_stored_hash_returns_401_not_500(register, login, session_factory, corrupted_hash):
    """Regression test: a damaged password_hash in the database used to crash login with a 500."""
    from app.models import User

    register()
    with session_factory() as s:
        s.query(User).update({User.password_hash: corrupted_hash})
        s.commit()
    r = login()
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid email or password"


def test_login_with_missing_field_returns_422(client):
    assert client.post("/auth/login", json={"email": "alice@example.com"}).status_code == 422


def test_password_change_invalidates_old_password(client, register, login):
    uid = register().json()["id"]
    client.put(f"/users/{uid}", json={"password": "new-password-1"})
    assert login().status_code == 401
    assert login(password="new-password-1").status_code == 200


# ---------- /auth/me ----------
def test_me_returns_the_logged_in_user(client, auth_header):
    r = client.get("/auth/me", headers=auth_header)
    assert r.status_code == 200 and r.json()["email"] == "alice@example.com"


def test_me_without_token(client):
    assert client.get("/auth/me").status_code == 403  # HTTPBearer behaviour in FastAPI 0.115


def test_me_with_wrong_scheme(client):
    assert client.get("/auth/me", headers={"Authorization": "Basic abc"}).status_code == 403


def test_me_with_garbage_token(client):
    r = client.get("/auth/me", headers=bearer("not-a-jwt"))
    assert r.status_code == 401 and r.json()["detail"] == "Invalid or expired token"


def test_me_with_expired_token(client, register, monkeypatch):
    uid = register().json()["id"]
    monkeypatch.setattr(security, "JWT_EXPIRE_SECONDS", -10)
    token = security.create_access_token(uid, "alice@example.com")
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401


def test_me_with_forged_token(client, register):
    uid = register().json()["id"]
    forged = jwt.encode({"sub": str(uid), "exp": 9999999999}, "attacker-secret", algorithm="HS256")
    assert client.get("/auth/me", headers=bearer(forged)).status_code == 401


def test_me_after_user_deleted(client, register, login):
    uid = register().json()["id"]
    token = login().json()["access_token"]
    client.delete(f"/users/{uid}")
    r = client.get("/auth/me", headers=bearer(token))
    assert r.status_code == 404 and r.json()["detail"] == "User not found"
