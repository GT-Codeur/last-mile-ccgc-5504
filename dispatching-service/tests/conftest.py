"""Fixtures shared by the unit and the integration tests.

The only thing that changes between the two levels is the `engine` fixture:
tests/unit/conftest.py gives SQLite in memory, tests/integration/conftest.py a real PostgreSQL.
"""
import os

# database.py reads DATABASE_URL at import time, so set it before importing the app.
# In-memory SQLite: the app's lifespan never creates a dispatch.db file on disk.
os.environ["DATABASE_URL"] = "sqlite://"

import pytest  # noqa: E402
import responses  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import clients  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402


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
def parcel_api():
    """Fake Parcel Service: every HTTP call made with `requests` is intercepted.
    TestClient uses httpx, so the calls to our own API are not affected."""
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        yield rsps


@pytest.fixture
def parcel_id():
    return "65a1b2c3d4e5f6a7b8c9d0e1"


@pytest.fixture
def parcel_url(parcel_id):
    return f"{clients.PARCEL_SERVICE_URL}/parcels/{parcel_id}"


@pytest.fixture
def parcel_ok(parcel_api, parcel_url, parcel_id):
    """The parcel exists, is CREATED, and the Parcel Service accepts status changes."""
    parcel_api.get(parcel_url, json={"id": parcel_id, "status": "CREATED"})
    parcel_api.patch(f"{parcel_url}/status", json={"id": parcel_id})
    return parcel_api


@pytest.fixture
def new_dispatch(client, parcel_id):
    def _create(driver_name="Dan", vehicle="Van 1"):
        return client.post(
            "/dispatches", json={"parcel_id": parcel_id, "driver_name": driver_name, "vehicle": vehicle}
        )

    return _create


@pytest.fixture
def dispatch_id(parcel_ok, new_dispatch):
    r = new_dispatch()
    assert r.status_code == 201, r.text
    return r.json()["id"]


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
