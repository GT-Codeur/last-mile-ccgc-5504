"""HTTP client used by the Dispatching Service to talk to the Parcel Service."""
import os
from typing import Optional

import requests

from . import observability

PARCEL_SERVICE_URL = os.getenv("PARCEL_SERVICE_URL", "http://parcel-service:8000")
TIMEOUT = float(os.getenv("HTTP_TIMEOUT_SECONDS", "5"))

# Dispatch status -> parcel status
STATUS_MAP = {
    "ASSIGNED": "DISPATCHED",
    "IN_TRANSIT": "IN_TRANSIT",
    "OUT_FOR_DELIVERY": "OUT_FOR_DELIVERY",
    "DELIVERED": "DELIVERED",
    "FAILED": "DELIVERY_FAILED",
    "CANCELLED": "CANCELLED",
}


class ParcelNotFound(Exception):
    pass


class InvalidTransition(Exception):
    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


def get_parcel(parcel_id: str) -> Optional[dict]:
    """Return the parcel, or None if it does not exist. Raises RequestException if the service is down."""
    resp = requests.get(
        f"{PARCEL_SERVICE_URL}/parcels/{parcel_id}", headers=observability.outgoing_headers(), timeout=TIMEOUT
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()


def update_parcel_status(parcel_id: str, dispatch_status: str, note: str = "") -> dict:
    """Update the parcel status through the Parcel Service API."""
    resp = requests.patch(
        f"{PARCEL_SERVICE_URL}/parcels/{parcel_id}/status",
        json={"status": STATUS_MAP[dispatch_status], "note": note},
        headers=observability.outgoing_headers(),
        timeout=TIMEOUT,
    )
    if resp.status_code == 404:
        raise ParcelNotFound()
    if resp.status_code == 409:
        raise InvalidTransition(resp.json().get("detail", "Invalid status change"))
    resp.raise_for_status()
    return resp.json()
