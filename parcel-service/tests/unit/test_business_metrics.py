"""Business metrics, log lines and request_id propagation of the Parcel Service."""
import pytest
import requests
import responses

from app import notifier, observability

URL = f"{notifier.NOTIFICATION_SERVICE_URL}/notifications"
PARCEL = {"status": "DELIVERED", "recipient_name": "Bob", "recipient_email": "bob@example.com",
          "tracking_number": "PCL-1234ABCD"}


# ---------- API (the notifier is replaced by the `notifications` fixture) ----------
def test_a_new_parcel_is_counted_and_logged(new_parcel, metric, json_logs):
    before = metric("parcelflow_parcels_created_total")
    parcel = new_parcel()
    assert metric("parcelflow_parcels_created_total") == before + 1
    line = next(line for line in json_logs if line["message"] == "parcel created")
    assert line["parcel_id"] == parcel["id"] and line["tracking_number"] == parcel["tracking_number"]


def test_status_changes_are_counted_by_status_and_logged(client, new_parcel, metric, json_logs):
    parcel = new_parcel()
    before = metric("parcelflow_parcel_status_changes_total", status="DISPATCHED")
    assert client.patch(f"/parcels/{parcel['id']}/status", json={"status": "DISPATCHED"}).status_code == 200
    assert metric("parcelflow_parcel_status_changes_total", status="DISPATCHED") == before + 1
    line = next(line for line in json_logs if line["message"] == "parcel status changed")
    assert (line["from_status"], line["to_status"]) == ("CREATED", "DISPATCHED")
    assert line["parcel_id"] == parcel["id"]


def test_a_refused_status_change_is_not_counted(client, new_parcel, metric):
    parcel = new_parcel()
    before = metric("parcelflow_parcel_status_changes_total", status="DELIVERED")
    assert client.patch(f"/parcels/{parcel['id']}/status", json={"status": "DELIVERED"}).status_code == 409
    assert metric("parcelflow_parcel_status_changes_total", status="DELIVERED") == before


# ---------- Notifier (the real one, HTTP faked with `responses`) ----------
@responses.activate
def test_the_request_id_is_passed_to_the_notification_service():
    responses.post(URL, status=201, json={})
    token = observability.request_id_var.set("trace-99")
    try:
        notifier.notify_status_change(PARCEL)
    finally:
        observability.request_id_var.reset(token)
    assert responses.calls[0].request.headers["X-Request-ID"] == "trace-99"


@responses.activate
def test_no_request_id_header_outside_a_request():
    responses.post(URL, status=201, json={})
    notifier.notify_status_change(PARCEL)
    assert "X-Request-ID" not in responses.calls[0].request.headers


@responses.activate
def test_a_delivered_notification_is_not_a_failure(metric, json_logs):
    responses.post(URL, status=201, json={})
    before = metric("parcelflow_notification_request_failures_total")
    notifier.notify_status_change(PARCEL)
    assert metric("parcelflow_notification_request_failures_total") == before
    assert not any(line["message"] == "notification not sent" for line in json_logs)


@pytest.mark.parametrize("reply,error", [
    ({"body": requests.ConnectionError("notification-service down")}, "notification-service down"),
    ({"status": 503, "json": {}}, "HTTP 503"),
])
@responses.activate
def test_a_lost_notification_is_counted_and_logged(metric, json_logs, reply, error):
    responses.post(URL, **reply)
    before = metric("parcelflow_notification_request_failures_total")
    notifier.notify_status_change(PARCEL)  # still no exception: best effort
    assert metric("parcelflow_notification_request_failures_total") == before + 1
    line = next(line for line in json_logs if line["message"] == "notification not sent")
    assert line["level"] == "WARNING" and error in line["error"]
    assert line["tracking_number"] == "PCL-1234ABCD" and "bob@example.com" not in str(line)
