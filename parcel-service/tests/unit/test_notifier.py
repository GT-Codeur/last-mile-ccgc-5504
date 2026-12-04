"""Unit tests of app/notifier.py. This file does not use `client`, so the REAL notifier runs
(only its HTTP calls to the Notification Service are faked with `responses`)."""
import json

import pytest
import requests
import responses

from app import notifier

URL = f"{notifier.NOTIFICATION_SERVICE_URL}/notifications"
PARCEL = {
    "status": "OUT_FOR_DELIVERY",
    "recipient_name": "Bob",
    "recipient_email": "bob@example.com",
    "tracking_number": "PCL-1234ABCD",
}


def test_every_status_has_a_readable_label():
    from app.schemas import ParcelStatus
    assert set(notifier.LABELS) == {s.value for s in ParcelStatus}


@responses.activate
def test_sends_a_readable_message_with_note():
    responses.post(URL, status=201, json={})
    notifier.notify_status_change(PARCEL, "Driver is 10 min away")
    body = json.loads(responses.calls[0].request.body)
    assert body == {
        "recipient": "bob@example.com",
        "subject": "Parcel PCL-1234ABCD: out for delivery",
        "message": "Hello Bob, your parcel PCL-1234ABCD is now: out for delivery. Note: Driver is 10 min away",
    }


@responses.activate
def test_message_without_note():
    responses.post(URL, status=201, json={})
    notifier.notify_status_change({**PARCEL, "status": "DELIVERED"})
    body = json.loads(responses.calls[0].request.body)
    assert body["message"] == "Hello Bob, your parcel PCL-1234ABCD is now: delivered."


@responses.activate
def test_unknown_status_falls_back_to_raw_value():
    responses.post(URL, status=201, json={})
    notifier.notify_status_change({**PARCEL, "status": "SOMETHING_NEW"})
    assert json.loads(responses.calls[0].request.body)["subject"] == "Parcel PCL-1234ABCD: SOMETHING_NEW"


@pytest.mark.parametrize("failure", [
    requests.ConnectionError("down"),
    requests.Timeout("too slow"),
])
@responses.activate
def test_network_failure_never_breaks_the_caller(failure):
    responses.post(URL, body=failure)
    notifier.notify_status_change(PARCEL)  # must not raise


@responses.activate
def test_server_error_never_breaks_the_caller():
    responses.post(URL, status=500)
    notifier.notify_status_change(PARCEL)  # must not raise
