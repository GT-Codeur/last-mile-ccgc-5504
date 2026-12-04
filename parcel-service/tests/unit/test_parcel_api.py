"""Unit tests of the Parcel Service API (mongomock + recorded notifications)."""
import re
from unittest.mock import MagicMock

import pytest
from bson import ObjectId

from app import main


# ---------- Health ----------
def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "service": "parcel-service"}


def test_ready(client, monkeypatch):
    monkeypatch.setattr(main, "client", MagicMock())
    assert client.get("/ready").json() == {"status": "ready"}


def test_ready_returns_503_when_database_is_down(client, monkeypatch):
    broken = MagicMock()
    broken.admin.command.side_effect = Exception("down")
    monkeypatch.setattr(main, "client", broken)
    assert client.get("/ready").status_code == 503


# ---------- Create ----------
def test_create_parcel(client, parcel_payload, notifications):
    r = client.post("/parcels", json=parcel_payload)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "CREATED"
    assert re.fullmatch(r"PCL-[0-9A-F]{8}", body["tracking_number"])
    assert [h["status"] for h in body["history"]] == ["CREATED"]
    assert body["history"][0]["note"] == "Parcel registered"
    for field, value in parcel_payload.items():
        assert body[field] == value
    assert notifications == [("CREATED", "")]


def test_tracking_numbers_are_unique(new_parcel):
    numbers = {new_parcel()["tracking_number"] for _ in range(20)}
    assert len(numbers) == 20


@pytest.mark.parametrize("field,value", [
    ("weight_kg", 0),
    ("weight_kg", -1),
    ("weight_kg", 1000.01),
    ("recipient_email", "nope"),
    ("recipient_email", "a b@c.com"),
    ("sender_name", ""),
    ("recipient_name", ""),
    ("delivery_address", ""),
    ("delivery_address", "x" * 501),
])
def test_invalid_parcel_returns_422(client, parcel_payload, notifications, field, value):
    assert client.post("/parcels", json={**parcel_payload, field: value}).status_code == 422
    assert notifications == []


@pytest.mark.parametrize("missing", ["sender_name", "recipient_email", "weight_kg"])
def test_missing_field_returns_422(client, parcel_payload, missing):
    payload = {k: v for k, v in parcel_payload.items() if k != missing}
    assert client.post("/parcels", json=payload).status_code == 422


def test_weight_limit_of_1000_kg_is_accepted(new_parcel):
    assert new_parcel(weight_kg=1000)["weight_kg"] == 1000


def test_client_cannot_choose_status_or_tracking_number(client, parcel_payload):
    r = client.post("/parcels", json={**parcel_payload, "status": "DELIVERED", "tracking_number": "PCL-HACKED00"})
    assert r.status_code == 201
    assert r.json()["status"] == "CREATED" and r.json()["tracking_number"] != "PCL-HACKED00"


def test_tracking_number_collision_gives_up_after_5_tries(client, parcel_payload, monkeypatch):
    monkeypatch.setattr(main.secrets, "token_hex", lambda n: "deadbeef")
    assert client.post("/parcels", json=parcel_payload).status_code == 201
    r = client.post("/parcels", json=parcel_payload)
    assert r.status_code == 500 and r.json()["detail"] == "Could not generate a tracking number"


def test_tracking_number_collision_retries_with_a_new_number(client, parcel_payload, monkeypatch):
    values = iter(["deadbeef", "deadbeef", "cafebabe"])
    monkeypatch.setattr(main.secrets, "token_hex", lambda n: next(values))
    assert client.post("/parcels", json=parcel_payload).json()["tracking_number"] == "PCL-DEADBEEF"
    assert client.post("/parcels", json=parcel_payload).json()["tracking_number"] == "PCL-CAFEBABE"


# ---------- Read ----------
def test_get_by_id(client, new_parcel):
    p = new_parcel()
    again = client.get(f"/parcels/{p['id']}").json()
    dates = {"created_at", "history"}
    assert {k: v for k, v in again.items() if k not in dates} == {k: v for k, v in p.items() if k not in dates}


def test_dates_are_the_same_in_post_and_get(client, new_parcel):
    """Regression test: POST used to return '...163703Z' and GET '...163000' (no time zone) (fixed)."""
    p = new_parcel()
    again = client.get(f"/parcels/{p['id']}").json()
    assert again["created_at"] == p["created_at"]
    assert again["history"] == p["history"]


def test_every_returned_date_is_utc(client, new_parcel, stored_parcel):
    """Covers parcels created through the API AND documents already in the database."""
    pid = new_parcel()["id"]
    client.patch(f"/parcels/{pid}/status", json={"status": "DISPATCHED"})
    stored_parcel("CREATED")
    for p in client.get("/parcels").json():
        dates = [p["created_at"]] + [h["timestamp"] for h in p["history"]]
        assert all(d.endswith("Z") for d in dates), dates


def test_old_naive_dates_in_the_database_are_returned_as_utc(client, collection, stored_parcel):
    """Documents written before the fix have dates without a time zone: they are UTC."""
    from datetime import datetime

    pid = stored_parcel("CREATED")
    naive = datetime(2026, 1, 15, 10, 30, 0)
    collection.update_one({}, {"$set": {"created_at": naive, "history.0.timestamp": naive}})
    body = client.get(f"/parcels/{pid}").json()
    assert body["created_at"] == "2026-01-15T10:30:00Z"
    assert body["history"][0]["timestamp"] == "2026-01-15T10:30:00Z"


@pytest.mark.parametrize("tracking", [str.upper, str.lower])
def test_track_is_case_insensitive(client, new_parcel, tracking):
    p = new_parcel()
    r = client.get(f"/parcels/track/{tracking(p['tracking_number'])}")
    assert r.status_code == 200 and r.json()["id"] == p["id"]


def test_unknown_tracking_number_returns_404(client):
    r = client.get("/parcels/track/PCL-00000000")
    assert r.status_code == 404 and r.json()["detail"] == "Parcel not found"


@pytest.mark.parametrize("bad_id", ["123", "not-an-object-id", str(ObjectId())])
def test_unknown_or_malformed_id_returns_404(client, bad_id):
    assert client.get(f"/parcels/{bad_id}").status_code == 404
    assert client.patch(f"/parcels/{bad_id}/status", json={"status": "DISPATCHED"}).status_code == 404


def test_list_filters_by_status(client, stored_parcel):
    stored_parcel("CREATED")
    stored_parcel("CANCELLED")
    stored_parcel("CANCELLED")
    assert len(client.get("/parcels").json()) == 3
    statuses = [p["status"] for p in client.get("/parcels", params={"status": "CANCELLED"}).json()]
    assert statuses == ["CANCELLED", "CANCELLED"]
    assert client.get("/parcels", params={"status": "DELIVERED"}).json() == []


def test_list_is_newest_first_and_paginated(client, new_parcel):
    ids = [new_parcel(sender_name=f"Shop {i}")["id"] for i in range(3)]
    assert [p["id"] for p in client.get("/parcels").json()] == ids[::-1]
    page = client.get("/parcels", params={"skip": 1, "limit": 1}).json()
    assert [p["id"] for p in page] == [ids[1]]
    # a negative skip is treated as 0
    assert len(client.get("/parcels", params={"skip": -5}).json()) == 3


# ---------- Update the status ----------
def test_full_delivery_flow(client, new_parcel, notifications):
    p = new_parcel()
    for step in ["DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"]:
        r = client.patch(f"/parcels/{p['id']}/status", json={"status": step, "note": step.lower()})
        assert r.status_code == 200
    body = client.get(f"/parcels/{p['id']}").json()
    assert [h["status"] for h in body["history"]] == [
        "CREATED", "DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert [s for s, _ in notifications] == [h["status"] for h in body["history"]]


def test_failed_delivery_can_be_retried(client, new_parcel):
    p = new_parcel()
    for step in ["DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERY_FAILED", "OUT_FOR_DELIVERY", "DELIVERED"]:
        assert client.patch(f"/parcels/{p['id']}/status", json={"status": step}).status_code == 200


@pytest.mark.parametrize("payload", [
    {"status": "LOST"},
    {"status": "DISPATCHED", "note": "n" * 501},
    {},
])
def test_invalid_status_update_returns_422(client, new_parcel, payload):
    assert client.patch(f"/parcels/{new_parcel()['id']}/status", json=payload).status_code == 422


def test_concurrent_change_is_detected(client, collection, stored_parcel, notifications, monkeypatch):
    """Someone changes the parcel between our read and our write: the guard must answer 409."""
    pid = stored_parcel("CREATED")
    real_find_one = collection.find_one
    already_interfered = []

    def read_then_someone_else_writes(*args, **kwargs):
        doc = real_find_one(*args, **kwargs)
        if not already_interfered:  # only the API's first read (mongomock calls find_one internally too)
            already_interfered.append(True)
            collection.update_one({"_id": doc["_id"]}, {"$set": {"status": "CANCELLED"}})
        return doc

    monkeypatch.setattr(collection, "find_one", read_then_someone_else_writes)
    r = client.patch(f"/parcels/{pid}/status", json={"status": "DISPATCHED"})
    assert r.status_code == 409 and "someone else" in r.json()["detail"]
    assert notifications == []
