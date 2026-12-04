"""Sends an alert to the Notification Service on every parcel status change.
Best effort: a notification problem must never break a parcel update."""
import logging
import os

import requests
from prometheus_client import Counter

from . import observability

NOTIFICATION_SERVICE_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://notification-service:8000")
TIMEOUT = float(os.getenv("HTTP_TIMEOUT_SECONDS", "5"))

logger = logging.getLogger(__name__)
NOTIFICATION_REQUEST_FAILURES = Counter(
    "parcelflow_notification_request_failures_total",
    "Status changes whose notification could not be handed to the Notification Service",
)

LABELS = {
    "CREATED": "registered",
    "DISPATCHED": "assigned to a driver",
    "IN_TRANSIT": "in transit",
    "OUT_FOR_DELIVERY": "out for delivery",
    "DELIVERED": "delivered",
    "DELIVERY_FAILED": "not delivered (delivery attempt failed)",
    "CANCELLED": "cancelled",
}


def notify_status_change(parcel: dict, note: str = "") -> None:
    label = LABELS.get(parcel["status"], parcel["status"])
    message = f"Hello {parcel['recipient_name']}, your parcel {parcel['tracking_number']} is now: {label}."
    if note:
        message += f" Note: {note}"
    try:
        resp = requests.post(
            f"{NOTIFICATION_SERVICE_URL}/notifications",
            json={
                "recipient": parcel["recipient_email"],
                "subject": f"Parcel {parcel['tracking_number']}: {label}",
                "message": message,
            },
            headers=observability.outgoing_headers(),
            timeout=TIMEOUT,
        )
        error = f"HTTP {resp.status_code}" if resp.status_code >= 400 else None
    except requests.RequestException as exc:
        error = str(exc)
    if error:
        # Still best effort: the parcel update goes on, but the problem is now visible.
        NOTIFICATION_REQUEST_FAILURES.inc()
        logger.warning(
            "notification not sent",
            extra={"tracking_number": parcel["tracking_number"], "status": parcel["status"], "error": error},
        )
