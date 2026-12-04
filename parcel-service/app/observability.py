"""Logs and metrics. This file is the same in the four ParcelFlow services.

Logs: one JSON object per line on stdout. Kubernetes keeps what containers write, and the log
collector sends it to Loki. Every line carries the request_id of the HTTP request being served, and
calls to another ParcelFlow service pass it on (header X-Request-ID): searching one request_id in
Grafana shows the whole path of a request through the services.

Metrics: GET /metrics, in the Prometheus text format: number of requests, errors and response
times per route. Each service adds its own business counters in main.py.
"""
import json
import logging
import os
import re
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from prometheus_fastapi_instrumentator import Instrumentator, metrics

REQUEST_ID_HEADER = "X-Request-ID"
# A request id coming from outside is reused only if it looks like one (no spaces, no new lines):
# a client must not be able to write fake lines in our logs.
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# Called every few seconds by Kubernetes (probes) and Prometheus: logged at DEBUG, kept out of the metrics.
QUIET_PATHS = ("/health", "/ready", "/metrics")
# Response-time buckets in seconds: fine enough to compute a useful 95th percentile.
LATENCY_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5)

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
access_logger = logging.getLogger("http")

# Attributes that every log record has. Any other attribute was given with extra={...}: it goes in the JSON.
# (color_message: uvicorn's copy of the message with terminal colour codes, useless in a log store.)
_STANDARD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message", "asctime", "taskName", "color_message",
}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        entry.update({k: v for k, v in vars(record).items() if k not in _STANDARD_ATTRS})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup_logging(service: str) -> None:
    """Send every log of the process to stdout as JSON. The level comes from LOG_LEVEL (default INFO)."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    # uvicorn's own messages (start-up, errors) go through the same JSON handler...
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    # ...and its access log is replaced by ours, which has the request_id and the duration.
    logging.getLogger("uvicorn.access").disabled = True


def outgoing_headers() -> dict:
    """Headers for a call to another ParcelFlow service, so that its logs carry the same request_id."""
    request_id = request_id_var.get()
    return {REQUEST_ID_HEADER: request_id} if request_id != "-" else {}


def _log_request(request: Request, status: int, started: float, exc_info: bool = False) -> None:
    path = request.url.path  # without the query string, which may contain e-mail addresses
    if status >= 500:
        level = logging.ERROR
    elif path in QUIET_PATHS and status < 400:
        level = logging.DEBUG
    else:
        level = logging.INFO
    access_logger.log(
        level,
        "request",
        exc_info=exc_info,
        extra={
            "method": request.method,
            "path": path,
            "status": status,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        },
    )


def instrument(app: FastAPI) -> None:
    """Add the request_id + access log middleware and the /metrics endpoint."""

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                _log_request(request, 500, started, exc_info=True)
                raise
            response.headers[REQUEST_ID_HEADER] = request_id
            _log_request(request, response.status_code, started)
            return response
        finally:
            request_id_var.reset(token)

    instrumentator = Instrumentator(
        excluded_handlers=list(QUIET_PATHS),
        should_instrument_requests_inprogress=True,
        inprogress_labels=True,
    )
    instrumentator.add(metrics.default(latency_lowr_buckets=LATENCY_BUCKETS))
    instrumentator.instrument(app).expose(app, include_in_schema=False)
