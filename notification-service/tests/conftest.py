"""Fixtures shared by the unit and the integration tests.

Two fixtures change between the levels:
  - `redis_conn`: fakeredis (unit) or a real Redis 7 container (integration)
  - `outbox`:     where the emails go: a Python list (unit) or a real Mailpit container (integration)

app/main.py imports `redis_client` by name, so the tests replace `app.main.redis_client` with monkeypatch.
"""
import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(monkeypatch, redis_conn, outbox):
    monkeypatch.setattr(main, "redis_client", redis_conn)
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def notification_payload():
    return {"recipient": "Bob@Example.com", "subject": "Parcel PCL-1234ABCD: delivered", "message": "Hello Bob"}


@pytest.fixture
def send(client, notification_payload):
    """POST a notification and return the response."""
    def _send(**overrides):
        return client.post("/notifications", json={**notification_payload, **overrides})

    return _send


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
