"""Business metrics, log lines and request_id propagation of the Dispatching Service."""
import requests
import responses


def test_a_dispatch_is_counted_and_logged(parcel_ok, new_dispatch, parcel_id, metric, json_logs):
    before = metric("parcelflow_dispatches_created_total")
    dispatch_id = new_dispatch().json()["id"]
    assert metric("parcelflow_dispatches_created_total") == before + 1
    line = next(line for line in json_logs if line["message"] == "dispatch created")
    assert line["dispatch_id"] == dispatch_id and line["parcel_id"] == parcel_id


def test_a_refused_dispatch_is_not_counted(parcel_api, parcel_url, new_dispatch, metric):
    parcel_api.get(parcel_url, status=404)
    before = metric("parcelflow_dispatches_created_total")
    assert new_dispatch().status_code == 404
    assert metric("parcelflow_dispatches_created_total") == before


def test_status_changes_are_counted_by_status_and_logged(client, dispatch_id, metric, json_logs):
    before = metric("parcelflow_dispatch_status_changes_total", status="IN_TRANSIT")
    assert client.patch(f"/dispatches/{dispatch_id}/status", json={"status": "IN_TRANSIT"}).status_code == 200
    assert metric("parcelflow_dispatch_status_changes_total", status="IN_TRANSIT") == before + 1
    line = next(line for line in json_logs if line["message"] == "dispatch status changed")
    assert (line["from_status"], line["to_status"]) == ("ASSIGNED", "IN_TRANSIT")


def test_parcel_service_down_on_create_is_counted_and_logged(parcel_api, parcel_url, new_dispatch, metric, json_logs):
    parcel_api.get(parcel_url, body=requests.ConnectionError("parcel-service down"))
    before = metric("parcelflow_parcel_service_unavailable_total")
    assert new_dispatch().status_code == 503
    assert metric("parcelflow_parcel_service_unavailable_total") == before + 1
    line = next(line for line in json_logs if line["message"] == "parcel service unavailable")
    assert line["level"] == "WARNING" and "parcel-service down" in line["error"]


def test_parcel_service_down_on_status_change_is_counted(client, parcel_ok, dispatch_id, parcel_url, metric):
    parcel_ok.replace(responses.PATCH, f"{parcel_url}/status", body=requests.ConnectionError("down"))
    before = metric("parcelflow_parcel_service_unavailable_total")
    assert client.patch(f"/dispatches/{dispatch_id}/status", json={"status": "IN_TRANSIT"}).status_code == 503
    assert metric("parcelflow_parcel_service_unavailable_total") == before + 1


def test_the_request_id_is_passed_to_the_parcel_service(client, parcel_ok, parcel_id):
    r = client.post(
        "/dispatches",
        json={"parcel_id": parcel_id, "driver_name": "Dan", "vehicle": "Van 1"},
        headers={"X-Request-ID": "trace-77"},
    )
    assert r.status_code == 201
    calls = parcel_ok.calls
    assert [c.request.method for c in calls] == ["GET", "PATCH"]
    assert all(c.request.headers["X-Request-ID"] == "trace-77" for c in calls)
