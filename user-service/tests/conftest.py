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


# ---------- Logs and metrics (app/observability.py) ----------
import json as _json  # noqa: E402
import logging as _logging  # noqa: E402

from prometheus_client import REGISTRY as _REGISTRY  # noqa: E402

from app import observability as _observability  # noqa: E402


class _JsonLines(_logging.Handler):
    def __init__(self):
        super().__init__()
        self.setFormatter(_observability.JsonFormatter("test"))
        self.lines = []

    def emit(self, record):
        # Formatted right away, like the real handler: the request_id is read while the request runs.
        self.lines.append(_json.loads(self.format(record)))


@pytest.fixture
def json_logs():
    """Every log line written during the test, already parsed from JSON (levels INFO and above)."""
    handler = _JsonLines()
    _logging.getLogger().addHandler(handler)
    yield handler.lines
    _logging.getLogger().removeHandler(handler)


@pytest.fixture
def metric():
    """metric(name, **labels) -> current value of a Prometheus series (0 if it does not exist yet).
    Counters are global to the process, so tests compare the value before and after."""
    def _value(name, **labels):
        return _REGISTRY.get_sample_value(name, labels) or 0.0

    return _value
