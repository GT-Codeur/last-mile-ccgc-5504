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
