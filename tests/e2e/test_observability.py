"""Every deployed service exposes its metrics and follows the request_id convention (Phase 3).
In Kubernetes each service has 2 pods and /metrics answers from one of them, so these tests check that
the series exist, not their values."""
import pytest
import requests

TIMEOUT = 10

BUSINESS_METRIC = {
    "user": "parcelflow_logins_total",
    "dispatch": "parcelflow_dispatches_created_total",
    "parcel": "parcelflow_parcels_created_total",
    "notification": "parcelflow_notifications_total",
}


@pytest.mark.parametrize("service", BUSINESS_METRIC)
def test_each_service_exposes_prometheus_metrics(urls, service):
    r = requests.get(f"{getattr(urls, service)}/metrics", timeout=TIMEOUT)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "http_request_duration_seconds_bucket" in r.text
    assert BUSINESS_METRIC[service] in r.text


@pytest.mark.parametrize("service", BUSINESS_METRIC)
def test_each_service_returns_the_request_id(urls, service):
    r = requests.get(f"{getattr(urls, service)}/health", headers={"X-Request-ID": "e2e-trace-1"}, timeout=TIMEOUT)
    assert r.headers["X-Request-ID"] == "e2e-trace-1"
