"""Fixtures shared by the unit and the integration tests.

The only thing that changes between the two levels is the `collection` fixture:
tests/unit/conftest.py gives mongomock (in memory), tests/integration/conftest.py a real MongoDB 7.

app/database.py connects at import time and app/main.py imports `parcels` by name,
so the tests replace `app.main.parcels` (and `app.main.client` for /ready) with monkeypatch.
"""
import secrets
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def notifications(monkeypatch):
    """Records every notification the service would send, as (status, note) pairs."""
    sent = []
    monkeypatch.setattr(
        main.notifier, "notify_status_change",
        lambda parcel, note="": sent.append((parcel["status"], note)),
    )
    return sent


@pytest.fixture
def client(monkeypatch, collection, notifications):
    # Patched BEFORE startup: the lifespan creates the unique index on this collection.
    monkeypatch.setattr(main, "parcels", collection)
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def parcel_payload():
    return {
        "sender_name": "Shop A",
        "recipient_name": "Bob",
        "recipient_email": "bob@example.com",
        "delivery_address": "1 Main St, Mississauga",
        "weight_kg": 2.5,
    }


@pytest.fixture
def new_parcel(client, parcel_payload):
    """Create a parcel through the API."""
    def _create(**overrides):
        r = client.post("/parcels", json={**parcel_payload, **overrides})
        assert r.status_code == 201, r.text
        return r.json()

    return _create


@pytest.fixture
def stored_parcel(collection):
    """Insert a parcel directly in the database, in any status (skips the API rules)."""
    def _make(status="CREATED"):
        now = datetime.now(timezone.utc)
        doc = {
            "tracking_number": "PCL-" + secrets.token_hex(4).upper(),
            "sender_name": "Shop A",
            "recipient_name": "Bob",
            "recipient_email": "bob@example.com",
            "delivery_address": "1 Main St",
            "weight_kg": 1.0,
            "status": status,
            "history": [{"status": status, "note": "", "timestamp": now}],
            "created_at": now,
        }
        return str(collection.insert_one(doc).inserted_id)

    return _make
