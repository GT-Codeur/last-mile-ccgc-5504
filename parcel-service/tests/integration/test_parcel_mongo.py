"""Integration tests: the Parcel Service against a real MongoDB 7.
These prove what mongomock only imitates: the real unique index, the real DuplicateKeyError,
the atomic find_one_and_update, and real Mongo datetimes."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from pymongo.errors import DuplicateKeyError

from app import main


def test_ready_against_real_database(client, mongo_client, monkeypatch):
    monkeypatch.setattr(main, "client", mongo_client)
    assert client.get("/ready").json() == {"status": "ready"}


def test_startup_creates_unique_tracking_index(client, collection):
    index = collection.index_information()["tracking_number_1"]
    assert index["unique"] is True


def test_duplicate_tracking_number_is_refused_by_the_database(client, collection, new_parcel):
    p = new_parcel()
    with pytest.raises(DuplicateKeyError):
        collection.insert_one({"tracking_number": p["tracking_number"]})


def test_collision_against_real_unique_index(client, parcel_payload, monkeypatch):
    monkeypatch.setattr(main.secrets, "token_hex", lambda n: "deadbeef")
    assert client.post("/parcels", json=parcel_payload).status_code == 201
    assert client.post("/parcels", json=parcel_payload).status_code == 500


def test_full_lifecycle_on_real_mongo(client, new_parcel, notifications):
    p = new_parcel()
    for s in ["DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"]:
        assert client.patch(f"/parcels/{p['id']}/status", json={"status": s}).status_code == 200
    body = client.get(f"/parcels/track/{p['tracking_number']}").json()
    assert [h["status"] for h in body["history"]] == [
        "CREATED", "DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert len(notifications) == 5


def test_dates_survive_the_mongo_round_trip(client, new_parcel):
    """A real MongoDB keeps milliseconds only and may return dates without a time zone:
    the API must still give back exactly the dates it returned on creation, in UTC."""
    p = new_parcel()
    client.patch(f"/parcels/{p['id']}/status", json={"status": "DISPATCHED"})
    again = client.get(f"/parcels/{p['id']}").json()
    assert again["created_at"] == p["created_at"]
    assert again["history"][0] == p["history"][0]
    assert all(d.endswith("Z") for d in [again["created_at"]] + [h["timestamp"] for h in again["history"]])


def test_status_filter_and_order_on_real_mongo(client, new_parcel):
    first, second = new_parcel(), new_parcel()
    client.patch(f"/parcels/{first['id']}/status", json={"status": "CANCELLED"})
    assert [p["id"] for p in client.get("/parcels").json()] == [second["id"], first["id"]]
    assert [p["id"] for p in client.get("/parcels", params={"status": "CANCELLED"}).json()] == [first["id"]]


def test_concurrent_updates_only_one_wins(client, new_parcel):
    """10 requests try the same change at the same time: the atomic update lets exactly one succeed."""
    p = new_parcel()

    def dispatch(_):
        return client.patch(f"/parcels/{p['id']}/status", json={"status": "DISPATCHED"}).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(dispatch, range(10)))
    assert codes.count(200) == 1 and codes.count(409) == 9
    history = client.get(f"/parcels/{p['id']}").json()["history"]
    assert [h["status"] for h in history] == ["CREATED", "DISPATCHED"]  # recorded once, not 10 times
