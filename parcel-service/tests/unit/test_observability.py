"""Unit tests of app/observability.py: JSON logs, request_id, /metrics.
This file is the same in the four services (so is app/observability.py)."""
import json
import logging

import pytest

from app import main, observability

# A real route of every service that is neither a probe nor /metrics, so it is logged and measured.
ROUTE = "/openapi.json"


# ---------- /metrics ----------
def test_metrics_endpoint_uses_the_prometheus_text_format(client):
    client.get(ROUTE)
    r = client.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "http_requests_total" in r.text
    assert "http_request_duration_seconds_bucket" in r.text


def test_each_request_is_counted_by_route_method_and_status(client, metric):
    labels = {"handler": ROUTE, "method": "GET", "status": "2xx"}
    before = metric("http_requests_total", **labels)
    client.get(ROUTE)
    client.get(ROUTE)
    assert metric("http_requests_total", **labels) == before + 2


def test_response_time_is_measured(client, metric):
    before = metric("http_request_duration_seconds_count", handler=ROUTE, method="GET")
    client.get(ROUTE)
    assert metric("http_request_duration_seconds_count", handler=ROUTE, method="GET") == before + 1


@pytest.mark.parametrize("path", ["/health", "/metrics"])
def test_probes_and_scrapes_are_not_counted(client, metric, path):
    client.get(path)
    assert metric("http_requests_total", handler=path, method="GET", status="2xx") == 0


def test_metrics_is_not_in_the_api_documentation(client):
    assert "/metrics" not in client.get("/openapi.json").json()["paths"]


# ---------- request_id ----------
def test_a_request_id_is_created_and_returned(client):
    request_id = client.get(ROUTE).headers["X-Request-ID"]
    assert len(request_id) == 32 and int(request_id, 16) >= 0  # uuid4 in hex


def test_every_request_gets_its_own_id(client):
    assert client.get(ROUTE).headers["X-Request-ID"] != client.get(ROUTE).headers["X-Request-ID"]


def test_a_request_id_from_the_caller_is_kept(client):
    assert client.get(ROUTE, headers={"X-Request-ID": "trace-42.a_b"}).headers["X-Request-ID"] == "trace-42.a_b"


@pytest.mark.parametrize("bad", ["with spaces", "x" * 65, "quote\"inside", "{json}"])
def test_a_suspicious_request_id_is_replaced(client, bad):
    """Only ids made of letters, digits, '.', '_' and '-' are reused: nobody can forge log content."""
    returned = client.get(ROUTE, headers={"X-Request-ID": bad}).headers["X-Request-ID"]
    assert returned != bad and len(returned) == 32


def test_outgoing_headers_outside_a_request_are_empty():
    assert observability.outgoing_headers() == {}


def test_outgoing_headers_carry_the_current_request_id():
    token = observability.request_id_var.set("abc-123")
    try:
        assert observability.outgoing_headers() == {"X-Request-ID": "abc-123"}
    finally:
        observability.request_id_var.reset(token)


# ---------- Access log ----------
def test_each_request_writes_one_json_access_line(client, json_logs):
    client.get(ROUTE, headers={"X-Request-ID": "req-1"})
    lines = [line for line in json_logs if line["message"] == "request"]
    assert len(lines) == 1
    line = lines[0]
    assert line["request_id"] == "req-1"
    assert line["level"] == "INFO" and line["logger"] == "http"
    assert (line["method"], line["path"], line["status"]) == ("GET", ROUTE, 200)
    assert isinstance(line["duration_ms"], float) and line["duration_ms"] >= 0
    assert line["time"].endswith("+00:00")


def test_client_errors_are_logged_at_info(client, json_logs):
    client.get("/no-such-route")
    line = next(line for line in json_logs if line["message"] == "request")
    assert line["status"] == 404 and line["level"] == "INFO"


def test_query_string_is_not_logged(client, json_logs):
    """Query strings can hold personal data (e-mail filters): only the path is written."""
    client.get(ROUTE + "?email=bob@example.com")
    lines = [line for line in json_logs if line["logger"] == "http"]  # (httpx, used by TestClient, logs its own URL)
    assert lines[0]["path"] == ROUTE and "bob@example.com" not in json.dumps(lines)


def test_probes_are_logged_only_at_debug(client, json_logs, caplog):
    client.get("/health")
    assert [line for line in json_logs if line["message"] == "request"] == []  # INFO: nothing
    caplog.set_level(logging.DEBUG)
    client.get("/health")
    line = next(line for line in json_logs if line["message"] == "request")
    assert line["level"] == "DEBUG" and line["path"] == "/health"


@pytest.fixture
def broken_route():
    def boom():
        raise RuntimeError("boom")

    main.app.add_api_route("/test-broken", boom)
    yield "/test-broken"
    main.app.router.routes = [r for r in main.app.router.routes if getattr(r, "path", "") != "/test-broken"]


def test_an_unexpected_error_is_logged_with_its_traceback(client, json_logs, broken_route):
    with pytest.raises(RuntimeError):  # TestClient re-raises server errors
        client.get(broken_route, headers={"X-Request-ID": "req-500"})
    line = next(line for line in json_logs if line["message"] == "request")
    assert line["level"] == "ERROR" and line["status"] == 500
    assert line["request_id"] == "req-500"
    assert "RuntimeError: boom" in line["exception"]


# ---------- JSON format and set-up ----------
def test_extra_fields_are_added_to_the_json_line(json_logs):
    logging.getLogger("app.test").info("something happened", extra={"parcel_id": "p1", "count": 3})
    line = json_logs[-1]
    assert line["message"] == "something happened"
    assert line["parcel_id"] == "p1" and line["count"] == 3
    assert line["request_id"] == "-"  # outside a request


def test_uvicorn_colour_codes_are_left_out(json_logs):
    logging.getLogger("uvicorn.error").info("Started", extra={"color_message": "\x1b[36mStarted\x1b[0m"})
    assert "color_message" not in json_logs[-1]


def test_values_json_does_not_know_are_written_as_text(json_logs):
    logging.getLogger("app.test").info("odd value", extra={"value": {1, 2}.__class__})
    assert json_logs[-1]["value"] == "<class 'set'>"


def test_setup_logging_writes_json_on_stdout_at_the_chosen_level(monkeypatch, capsys):
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    monkeypatch.setenv("LOG_LEVEL", "warning")
    try:
        observability.setup_logging("demo-service")
        assert root.level == logging.WARNING
        assert logging.getLogger("uvicorn.access").disabled
        logging.getLogger("app.test").info("hidden")
        logging.getLogger("app.test").warning("shown")
        printed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert [(p["service"], p["message"]) for p in printed] == [("demo-service", "shown")]
    finally:
        root.handlers, root.level = saved_handlers, saved_level
