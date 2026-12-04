"""Unit tests of the Dispatching Service API (SQLite in memory + fake Parcel Service)."""
import json

import pytest
import requests
import responses

from app.database import get_db
from app.main import app


# ---------- Health ----------
def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "service": "dispatching-service"}


def test_ready(client):
    assert client.get("/ready").json() == {"status": "ready"}


def test_ready_returns_503_when_database_is_down(client):
    class BrokenSession:
        def execute(self, *_):
            raise RuntimeError("db down")

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    assert client.get("/ready").status_code == 503


# ---------- Create a dispatch ----------
def test_create_dispatch_assigns_the_parcel(parcel_ok, new_dispatch, parcel_id):
    r = new_dispatch(driver_name="Dan", vehicle="Van 1")
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "ASSIGNED"
    assert body["parcel_id"] == parcel_id and body["driver_name"] == "Dan" and body["vehicle"] == "Van 1"
    # The Parcel Service was told to move the parcel to DISPATCHED
    sent = json.loads(parcel_ok.calls[-1].request.body)
    assert sent == {"status": "DISPATCHED", "note": "Assigned to Dan"}


def test_vehicle_is_optional(client, parcel_ok, parcel_id):
    r = client.post("/dispatches", json={"parcel_id": parcel_id, "driver_name": "Dan"})
    assert r.status_code == 201 and r.json()["vehicle"] == ""


@pytest.mark.parametrize("payload", [
    {"driver_name": "Dan"},                                  # parcel_id missing
    {"parcel_id": "", "driver_name": "Dan"},                 # empty parcel_id
    {"parcel_id": "x" * 65, "driver_name": "Dan"},           # too long
    {"parcel_id": "p1"},                                     # driver missing
    {"parcel_id": "p1", "driver_name": ""},                  # empty driver
    {"parcel_id": "p1", "driver_name": "Dan", "vehicle": "v" * 101},
])
def test_invalid_payload_returns_422_without_calling_parcel_service(client, parcel_api, payload):
    assert client.post("/dispatches", json=payload).status_code == 422
    assert len(parcel_api.calls) == 0


def test_unknown_parcel_returns_404(client, parcel_api, parcel_url, new_dispatch):
    parcel_api.get(parcel_url, status=404)
    r = new_dispatch()
    assert r.status_code == 404 and r.json()["detail"] == "Parcel not found"
    assert client.get("/dispatches").json() == []


@pytest.mark.parametrize("status", ["DISPATCHED", "IN_TRANSIT", "DELIVERED", "CANCELLED"])
def test_parcel_not_in_created_status_returns_409(client, parcel_api, parcel_url, parcel_id, new_dispatch, status):
    parcel_api.get(parcel_url, json={"id": parcel_id, "status": status})
    r = new_dispatch()
    assert r.status_code == 409 and r.json()["detail"] == f"Parcel is already {status}"
    assert client.get("/dispatches").json() == []


def test_refused_transition_rolls_back(client, parcel_api, parcel_url, parcel_id, new_dispatch):
    """The dispatch row is flushed BEFORE the Parcel Service call: it must be rolled back."""
    parcel_api.get(parcel_url, json={"id": parcel_id, "status": "CREATED"})
    parcel_api.patch(f"{parcel_url}/status", status=409, json={"detail": "Cannot change status"})
    r = new_dispatch()
    assert r.status_code == 409 and r.json()["detail"] == "Cannot change status"
    assert client.get("/dispatches").json() == []


def test_parcel_deleted_between_read_and_update_rolls_back(client, parcel_api, parcel_url, parcel_id, new_dispatch):
    parcel_api.get(parcel_url, json={"id": parcel_id, "status": "CREATED"})
    parcel_api.patch(f"{parcel_url}/status", status=404)
    assert new_dispatch().status_code == 404
    assert client.get("/dispatches").json() == []


@pytest.mark.parametrize("fail_on", ["get", "patch"])
def test_parcel_service_down_returns_503_and_saves_nothing(
    client, parcel_api, parcel_url, parcel_id, new_dispatch, fail_on
):
    down = requests.ConnectionError("parcel-service down")
    if fail_on == "get":
        parcel_api.get(parcel_url, body=down)
    else:
        parcel_api.get(parcel_url, json={"id": parcel_id, "status": "CREATED"})
        parcel_api.patch(f"{parcel_url}/status", body=down)
    r = new_dispatch()
    assert r.status_code == 503 and r.json()["detail"] == "Parcel Service is unavailable"
    assert client.get("/dispatches").json() == []


def test_parcel_service_error_500_returns_503(client, parcel_api, parcel_url, new_dispatch):
    parcel_api.get(parcel_url, status=500)
    assert new_dispatch().status_code == 503


# ---------- Read dispatches ----------
def test_get_dispatch(client, dispatch_id):
    r = client.get(f"/dispatches/{dispatch_id}")
    assert r.status_code == 200 and r.json()["id"] == dispatch_id


def test_unknown_dispatch_returns_404(client):
    assert client.get("/dispatches/999").status_code == 404


def test_filter_by_driver_and_parcel(client, dispatch_id, parcel_id):
    assert len(client.get("/dispatches", params={"driver_name": "Dan"}).json()) == 1
    assert client.get("/dispatches", params={"driver_name": "Other"}).json() == []
    assert len(client.get("/dispatches", params={"parcel_id": parcel_id}).json()) == 1
    assert client.get("/dispatches", params={"parcel_id": "other"}).json() == []


def test_list_pagination(client, parcel_ok, new_dispatch):
    ids = [new_dispatch(driver_name=f"Driver {i}").json()["id"] for i in range(3)]
    page = client.get("/dispatches", params={"skip": 1, "limit": 1}).json()
    assert [d["id"] for d in page] == [ids[1]]
    # a negative skip is treated as 0
    assert [d["id"] for d in client.get("/dispatches", params={"skip": -5}).json()] == ids


# ---------- Update the status ----------
@pytest.mark.parametrize("dispatch_status,parcel_status", [
    ("IN_TRANSIT", "IN_TRANSIT"),
    ("OUT_FOR_DELIVERY", "OUT_FOR_DELIVERY"),
    ("DELIVERED", "DELIVERED"),
    ("FAILED", "DELIVERY_FAILED"),
    ("CANCELLED", "CANCELLED"),
])
def test_status_update_is_mapped_for_parcel_service(client, parcel_ok, dispatch_id, dispatch_status, parcel_status):
    r = client.patch(f"/dispatches/{dispatch_id}/status", json={"status": dispatch_status, "note": "n"})
    assert r.status_code == 200 and r.json()["status"] == dispatch_status
    assert json.loads(parcel_ok.calls[-1].request.body) == {"status": parcel_status, "note": "n"}


def test_refused_status_change_keeps_old_status(client, parcel_ok, dispatch_id, parcel_url):
    parcel_ok.replace(responses.PATCH, f"{parcel_url}/status", status=409, json={"detail": "nope"})
    r = client.patch(f"/dispatches/{dispatch_id}/status", json={"status": "DELIVERED"})
    assert r.status_code == 409 and r.json()["detail"] == "nope"
    assert client.get(f"/dispatches/{dispatch_id}").json()["status"] == "ASSIGNED"


def test_status_change_when_parcel_was_deleted(client, parcel_ok, dispatch_id, parcel_url):
    parcel_ok.replace(responses.PATCH, f"{parcel_url}/status", status=404)
    r = client.patch(f"/dispatches/{dispatch_id}/status", json={"status": "IN_TRANSIT"})
    assert r.status_code == 404 and r.json()["detail"] == "Parcel no longer exists"
    assert client.get(f"/dispatches/{dispatch_id}").json()["status"] == "ASSIGNED"


def test_status_change_when_parcel_service_is_down(client, parcel_ok, dispatch_id, parcel_url):
    parcel_ok.replace(responses.PATCH, f"{parcel_url}/status", body=requests.ConnectionError("down"))
    assert client.patch(f"/dispatches/{dispatch_id}/status", json={"status": "IN_TRANSIT"}).status_code == 503
    assert client.get(f"/dispatches/{dispatch_id}").json()["status"] == "ASSIGNED"


@pytest.mark.parametrize("payload", [
    {"status": "ASSIGNED"},             # only set when the dispatch is created
    {"status": "LOST"},                 # not a status at all
    {"status": "DELIVERED", "note": "n" * 501},
    {},
])
def test_invalid_status_update_returns_422(client, dispatch_id, payload):
    assert client.patch(f"/dispatches/{dispatch_id}/status", json=payload).status_code == 422


def test_status_update_of_unknown_dispatch_returns_404_without_calling_parcel_service(client, parcel_api):
    assert client.patch("/dispatches/999/status", json={"status": "DELIVERED"}).status_code == 404
    assert len(parcel_api.calls) == 0
