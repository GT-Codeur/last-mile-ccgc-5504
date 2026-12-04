"""Unit tests of the HTTP client that talks to the Parcel Service (app/clients.py)."""
import json

import pytest
import requests
import responses

from app import clients
from app.schemas import DispatchUpdateStatus

URL = f"{clients.PARCEL_SERVICE_URL}/parcels/p1"


def test_status_map_covers_every_dispatch_status():
    """Adding a dispatch status without mapping it would crash with KeyError at runtime."""
    assert {s.value for s in DispatchUpdateStatus} | {"ASSIGNED"} == set(clients.STATUS_MAP)


def test_status_map_targets_are_parcel_statuses():
    parcel_statuses = {"CREATED", "DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY",
                       "DELIVERED", "DELIVERY_FAILED", "CANCELLED"}
    assert set(clients.STATUS_MAP.values()) <= parcel_statuses


@responses.activate
def test_get_parcel_returns_the_parcel():
    responses.get(URL, json={"id": "p1", "status": "CREATED"})
    assert clients.get_parcel("p1") == {"id": "p1", "status": "CREATED"}


@responses.activate
def test_get_parcel_returns_none_on_404():
    responses.get(URL, status=404)
    assert clients.get_parcel("p1") is None


@responses.activate
def test_get_parcel_raises_on_server_error():
    responses.get(URL, status=500)
    with pytest.raises(requests.HTTPError):
        clients.get_parcel("p1")


@responses.activate
def test_get_parcel_raises_when_service_is_down():
    responses.get(URL, body=requests.ConnectionError("down"))
    with pytest.raises(requests.RequestException):
        clients.get_parcel("p1")


@responses.activate
def test_update_sends_mapped_status_and_note():
    responses.patch(f"{URL}/status", json={"id": "p1", "status": "DELIVERY_FAILED"})
    assert clients.update_parcel_status("p1", "FAILED", "nobody home")["status"] == "DELIVERY_FAILED"
    assert json.loads(responses.calls[0].request.body) == {"status": "DELIVERY_FAILED", "note": "nobody home"}


@responses.activate
def test_update_raises_invalid_transition_with_detail():
    responses.patch(f"{URL}/status", status=409,
                    json={"detail": "Cannot change status from DELIVERED to IN_TRANSIT"})
    with pytest.raises(clients.InvalidTransition) as exc:
        clients.update_parcel_status("p1", "IN_TRANSIT")
    assert exc.value.detail == "Cannot change status from DELIVERED to IN_TRANSIT"


@responses.activate
def test_update_raises_parcel_not_found():
    responses.patch(f"{URL}/status", status=404)
    with pytest.raises(clients.ParcelNotFound):
        clients.update_parcel_status("p1", "DELIVERED")


@responses.activate
def test_update_raises_on_server_error():
    responses.patch(f"{URL}/status", status=500)
    with pytest.raises(requests.HTTPError):
        clients.update_parcel_status("p1", "DELIVERED")
