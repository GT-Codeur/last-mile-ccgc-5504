"""Integration tests: the Dispatching Service against a real PostgreSQL 16.
The Parcel Service is still faked: only the database is real here."""
import time

import requests
from sqlalchemy import inspect, text

from app import models


def test_ready_against_real_database(client):
    assert client.get("/ready").json() == {"status": "ready"}


def test_schema_created_on_postgres(client, engine):
    columns = {c["name"] for c in inspect(engine).get_columns("dispatches")}
    assert columns == {"id", "parcel_id", "driver_name", "vehicle", "status", "created_at", "updated_at"}


def test_full_delivery_on_postgres(client, parcel_ok, dispatch_id):
    for step in ["IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"]:
        r = client.patch(f"/dispatches/{dispatch_id}/status", json={"status": step})
        assert r.status_code == 200 and r.json()["status"] == step
    assert client.get(f"/dispatches/{dispatch_id}").json()["status"] == "DELIVERED"


def test_data_is_really_committed(client, dispatch_id, session_factory):
    """Read the row through a separate session, outside the API."""
    with session_factory() as s:
        row = s.get(models.Dispatch, dispatch_id)
        assert row.status == "ASSIGNED" and row.driver_name == "Dan"


def test_rollback_on_real_postgres_transaction(client, parcel_api, parcel_url, parcel_id, new_dispatch, engine):
    """The INSERT is flushed to Postgres before the Parcel Service call fails: it must not survive."""
    parcel_api.get(parcel_url, json={"id": parcel_id, "status": "CREATED"})
    parcel_api.patch(f"{parcel_url}/status", body=requests.ConnectionError("down"))
    assert new_dispatch().status_code == 503
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM dispatches")).scalar() == 0


def test_updated_at_changes_on_status_update(client, parcel_ok, dispatch_id):
    before = client.get(f"/dispatches/{dispatch_id}").json()
    time.sleep(0.01)
    after = client.patch(f"/dispatches/{dispatch_id}/status", json={"status": "IN_TRANSIT"}).json()
    assert after["created_at"] == before["created_at"]
    assert after["updated_at"] > before["updated_at"]


def test_ids_are_sequential_and_listing_is_ordered(client, parcel_ok, new_dispatch):
    ids = [new_dispatch(driver_name=f"Driver {i}").json()["id"] for i in range(3)]
    assert ids == sorted(ids)
    assert [d["id"] for d in client.get("/dispatches").json()] == ids
