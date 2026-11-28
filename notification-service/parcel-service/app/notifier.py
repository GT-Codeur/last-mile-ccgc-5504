"""Sends an alert to the Notification Service on every parcel status change.
Best effort: a notification problem must never break a parcel update."""
import os

import requests

NOTIFICATION_SERVICE_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://notification-service:8000")
TIMEOUT = float(os.getenv("HTTP_TIMEOUT_SECONDS", "5"))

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
        requests.post(
            f"{NOTIFICATION_SERVICE_URL}/notifications",
            json={
                "recipient": parcel["recipient_email"],
                "subject": f"Parcel {parcel['tracking_number']}: {label}",
                "message": message,
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException:
        pass
