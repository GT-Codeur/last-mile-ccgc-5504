"""Fixtures shared by the unit and the integration tests.

The only thing that changes between the two levels is the `engine` fixture:
tests/unit/conftest.py gives SQLite in memory, tests/integration/conftest.py a real PostgreSQL.
"""
import os

# database.py and security.py read these at import time, so set them before importing the app.
# In-memory SQLite: the app's lifespan never creates a user.db file on disk.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["JWT_SECRET"] = "test-secret"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import security  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    """200 000 PBKDF2 rounds is right for production but makes every test slow."""
    monkeypatch.setattr(security, "_ITERATIONS", 1_000)


@pytest.fixture
def session_factory(engine):
    Base.metadata.drop_all(engine)  # every test starts with empty tables
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


@pytest.fixture
def client(session_factory):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def register(client):
    def _register(email="alice@example.com", password="password123", name="Alice"):
        return client.post("/users", json={"email": email, "full_name": name, "password": password})

    return _register


@pytest.fixture
def login(client):
    def _login(email="alice@example.com", password="password123"):
        return client.post("/auth/login", json={"email": email, "password": password})

    return _login


@pytest.fixture
def auth_header(register, login):
    """Register the default user, log in, and return the Authorization header."""
    register()
    token = login().json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
