"""End-to-end fixtures. The same suite runs against:
  - Docker Compose            (defaults: localhost:8001-8004 and 8025)
  - Minikube via port-forward (scripts/k8s_portforward.sh uses the same localhost ports)
  - Minikube via NodePort     (set USER_URL, DISPATCH_URL, PARCEL_URL, NOTIFICATION_URL, MAILPIT_URL)
"""
import os
import time
import uuid
from types import SimpleNamespace

import pytest
import requests

TIMEOUT = 10  # seconds per HTTP call


@pytest.fixture(scope="session")
def urls():
    return SimpleNamespace(
        user=os.getenv("USER_URL", "http://localhost:8001"),
        dispatch=os.getenv("DISPATCH_URL", "http://localhost:8002"),
        parcel=os.getenv("PARCEL_URL", "http://localhost:8003"),
        notification=os.getenv("NOTIFICATION_URL", "http://localhost:8004"),
        mailpit=os.getenv("MAILPIT_URL", "http://localhost:8025"),
    )


@pytest.fixture(scope="session", autouse=True)
def stack_is_ready(urls):
    """Wait (max 2 minutes) until every service AND its database answers /ready."""
    deadline = time.time() + 120
    for base in [urls.user, urls.dispatch, urls.parcel, urls.notification]:
        while True:
            try:
                if requests.get(f"{base}/ready", timeout=2).status_code == 200:
                    break
            except requests.RequestException:
                pass
            if time.time() > deadline:
                pytest.fail(f"{base} is not ready after 2 minutes")
            time.sleep(2)


@pytest.fixture
def email():
    """Unique per test: tests are independent and can run again and again on the same environment."""
    return f"e2e-{uuid.uuid4().hex[:12]}@example.com"


@pytest.fixture
def new_parcel(urls, email):
    def _create():
        r = requests.post(f"{urls.parcel}/parcels", timeout=TIMEOUT, json={
            "sender_name": "Shop A",
            "recipient_name": "E2E Customer",
            "recipient_email": email,
            "delivery_address": "1 Main St, Mississauga",
            "weight_kg": 2.5,
        })
        assert r.status_code == 201, r.text
        return r.json()

    return _create


@pytest.fixture
def dispatch(urls):
    def _dispatch(parcel_id):
        return requests.post(f"{urls.dispatch}/dispatches", timeout=TIMEOUT, json={
            "parcel_id": parcel_id, "driver_name": "Driver One", "vehicle": "Van 12"})

    return _dispatch


@pytest.fixture
def move(urls):
    """Change the status of a dispatch; returns the response."""
    def _move(dispatch_id, status, note=""):
        return requests.patch(f"{urls.dispatch}/dispatches/{dispatch_id}/status", timeout=TIMEOUT,
                              json={"status": status, "note": note})

    return _move


@pytest.fixture
def eventually():
    """Retry a check until it is true (for things that arrive a little later, like emails)."""
    def _wait(condition, timeout=15, message="condition not met in time"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if condition():
                return
            time.sleep(0.5)
        pytest.fail(message)

    return _wait
