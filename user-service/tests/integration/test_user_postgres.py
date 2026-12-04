"""Integration tests: the User Service against a real PostgreSQL 16."""
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DataError, IntegrityError

from app.models import User


def test_ready_against_real_database(client):
    assert client.get("/ready").json() == {"status": "ready"}


def test_schema_created_on_postgres(client, engine):
    columns = {c["name"] for c in inspect(engine).get_columns("users")}
    assert columns == {"id", "email", "full_name", "password_hash", "created_at"}


def test_full_lifecycle_on_postgres(client, register, login):
    uid = register().json()["id"]
    token = login().json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/auth/me", headers=headers).json()["id"] == uid
    assert client.put(f"/users/{uid}", json={"full_name": "Alice B"}).json()["full_name"] == "Alice B"
    assert client.delete(f"/users/{uid}").status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 404


def test_password_hash_is_stored_not_the_password(client, register, engine):
    register()
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT password_hash FROM users")).scalar_one()
    assert "password123" not in stored and "$" in stored


def test_unique_email_is_enforced_by_the_database(client, session_factory):
    """The API also relies on this constraint when two registrations race
    (the IntegrityError branch of create_user)."""
    with session_factory() as s:
        s.add(User(email="dup@x.com", full_name="A", password_hash="x"))
        s.commit()
        s.add(User(email="dup@x.com", full_name="B", password_hash="y"))
        with pytest.raises(IntegrityError):
            s.commit()


def test_column_length_is_enforced_by_the_database(client, session_factory):
    """SQLite ignores VARCHAR(255); Postgres does not. Only a real database shows this."""
    with session_factory() as s:
        s.add(User(email="long@x.com", full_name="X" * 256, password_hash="x"))
        with pytest.raises(DataError):
            s.commit()


def test_ids_are_sequential_and_listing_is_ordered(client, register):
    ids = [register(email=f"u{i}@example.com").json()["id"] for i in range(3)]
    assert ids == sorted(ids)
    assert [u["id"] for u in client.get("/users").json()] == ids
