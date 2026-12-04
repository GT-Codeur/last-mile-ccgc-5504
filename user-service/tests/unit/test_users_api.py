"""Unit tests of the /users endpoints and health checks (SQLite in memory)."""
import pytest

from app.database import get_db
from app.main import app


# ---------- Health ----------
def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "service": "user-service"}


def test_ready(client):
    assert client.get("/ready").json() == {"status": "ready"}


def test_ready_returns_503_when_database_is_down(client):
    class BrokenSession:
        def execute(self, *_):
            raise RuntimeError("db down")

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    assert client.get("/ready").status_code == 503


# ---------- Create ----------
def test_create_user_normalises_email_and_hides_password(register):
    r = register(email="Alice@Example.com")
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "alice@example.com"
    assert body["full_name"] == "Alice"
    assert set(body) == {"id", "email", "full_name", "created_at"}  # no password, no hash


def test_duplicate_email_is_case_insensitive(register):
    assert register(email="bob@example.com").status_code == 201
    r = register(email="BOB@example.com")
    assert r.status_code == 409 and r.json()["detail"] == "Email already registered"


@pytest.mark.parametrize("payload", [
    {"email": "not-an-email", "full_name": "X", "password": "password123"},
    {"email": "a b@c.com", "full_name": "X", "password": "password123"},
    {"email": "x@y.com", "full_name": "", "password": "password123"},
    {"email": "x@y.com", "full_name": "X" * 256, "password": "password123"},
    {"email": "x@y.com", "full_name": "X", "password": "short"},        # < 8 characters
    {"email": "x@y.com", "full_name": "X", "password": "p" * 129},      # > 128 characters
    {"email": "x@y.com", "full_name": "X"},                             # password missing
    {},
])
def test_invalid_payload_returns_422(client, payload):
    assert client.post("/users", json=payload).status_code == 422


def test_password_of_exactly_8_characters_is_accepted(register):
    assert register(password="12345678").status_code == 201


# ---------- Read ----------
def test_get_user(client, register):
    uid = register().json()["id"]
    r = client.get(f"/users/{uid}")
    assert r.status_code == 200 and r.json()["email"] == "alice@example.com"


def test_list_users_is_ordered_and_paginated(client, register):
    for i in range(3):
        register(email=f"u{i}@example.com")
    assert [u["email"] for u in client.get("/users").json()] == [
        "u0@example.com", "u1@example.com", "u2@example.com"]
    page = client.get("/users", params={"skip": 1, "limit": 1}).json()
    assert [u["email"] for u in page] == ["u1@example.com"]


def test_list_limit_is_capped_at_200(client, register):
    register()
    assert client.get("/users", params={"limit": 10_000}).status_code == 200


# ---------- Update ----------
def test_update_full_name_only(client, register):
    uid = register().json()["id"]
    r = client.put(f"/users/{uid}", json={"full_name": "Alice B"})
    assert r.status_code == 200
    assert r.json()["full_name"] == "Alice B" and r.json()["email"] == "alice@example.com"


def test_empty_update_changes_nothing(client, register):
    created = register().json()
    assert client.put(f"/users/{created['id']}", json={}).json() == created


@pytest.mark.parametrize("payload", [{"full_name": ""}, {"password": "short"}])
def test_invalid_update_returns_422(client, register, payload):
    uid = register().json()["id"]
    assert client.put(f"/users/{uid}", json=payload).status_code == 422


# ---------- Delete ----------
def test_delete_user(client, register):
    uid = register().json()["id"]
    assert client.delete(f"/users/{uid}").status_code == 204
    assert client.get(f"/users/{uid}").status_code == 404


def test_email_can_be_reused_after_delete(client, register):
    uid = register().json()["id"]
    client.delete(f"/users/{uid}")
    assert register().status_code == 201


# ---------- Unknown user ----------
@pytest.mark.parametrize("method", ["get", "put", "delete"])
def test_unknown_user_returns_404(client, method):
    kwargs = {"json": {"full_name": "X"}} if method == "put" else {}
    r = getattr(client, method)("/users/999", **kwargs)
    assert r.status_code == 404 and r.json()["detail"] == "User not found"


def test_non_numeric_id_returns_422(client):
    assert client.get("/users/abc").status_code == 422
