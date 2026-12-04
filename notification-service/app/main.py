import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import FastAPI, HTTPException, status
from prometheus_client import Counter

from . import mailer, observability, schemas
from .database import redis_client

SERVICE = "notification-service"
observability.setup_logging(SERVICE)
logger = logging.getLogger(__name__)

# Business metric (the HTTP metrics come from observability.instrument)
NOTIFICATIONS = Counter("parcelflow_notifications_total", "E-mails handled, by result (SENT or FAILED)", ["status"])
for _state in ("SENT", "FAILED"):
    NOTIFICATIONS.labels(status=_state)  # so both series exist (at 0) before the first e-mail

app = FastAPI(title="Notification Service", version="1.0.0")
observability.instrument(app)

# Redis layout:
#   notification:seq               counter for ids
#   notification:<id>              hash with the notification fields
#   notifications:all              list of ids (newest first)
#   notifications:recipient:<mail> list of ids for one recipient (newest first)


def to_out(notification_id, data: dict) -> dict:
    return {
        "id": int(notification_id),
        "recipient": data["recipient"],
        "subject": data["subject"],
        "message": data["message"],
        "status": data["status"],
        "error": data.get("error") or None,
        "created_at": data["created_at"],
    }


def load_many(ids: List[str]) -> List[dict]:
    pipe = redis_client.pipeline()
    for i in ids:
        pipe.hgetall(f"notification:{i}")
    return [to_out(i, data) for i, data in zip(ids, pipe.execute()) if data]


# ---------- Health ----------
@app.get("/health", tags=["health"])
def health():
    """Liveness: the process is up."""
    return {"status": "ok", "service": SERVICE}


@app.get("/ready", tags=["health"])
def ready():
    """Readiness: Redis answers."""
    try:
        redis_client.ping()
    except Exception:
        raise HTTPException(status_code=503, detail="Database not reachable")
    return {"status": "ready"}


# ---------- Notifications ----------
@app.post("/notifications", response_model=schemas.NotificationOut, status_code=status.HTTP_201_CREATED, tags=["notifications"])
def send_notification(payload: schemas.NotificationCreate):
    """Send an email and keep a record of it in Redis (SENT or FAILED)."""
    recipient = payload.recipient.lower()
    state, error = "SENT", ""
    try:
        mailer.send_email(recipient, payload.subject, payload.message)
    except Exception as exc:
        state, error = "FAILED", str(exc)[:500]

    data = {
        "recipient": recipient,
        "subject": payload.subject,
        "message": payload.message,
        "status": state,
        "error": error,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        notification_id = redis_client.incr("notification:seq")
        pipe = redis_client.pipeline()
        pipe.hset(f"notification:{notification_id}", mapping=data)
        pipe.lpush("notifications:all", notification_id)
        pipe.lpush(f"notifications:recipient:{recipient}", notification_id)
        pipe.execute()
    except Exception as exc:
        logger.error("notification not stored", extra={"error": str(exc)})
        raise HTTPException(status_code=503, detail="Database not reachable")
    NOTIFICATIONS.labels(status=state).inc()
    if state == "SENT":
        logger.info("notification sent", extra={"notification_id": notification_id})
    else:
        logger.warning("notification failed", extra={"notification_id": notification_id, "error": error})
    return to_out(notification_id, data)


@app.get("/notifications", response_model=List[schemas.NotificationOut], tags=["notifications"])
def list_notifications(recipient: Optional[str] = None, skip: int = 0, limit: int = 50):
    key = f"notifications:recipient:{recipient.lower()}" if recipient else "notifications:all"
    skip, limit = max(skip, 0), min(limit, 200)
    ids = redis_client.lrange(key, skip, skip + limit - 1)
    return load_many(ids)


@app.get("/notifications/{notification_id}", response_model=schemas.NotificationOut, tags=["notifications"])
def get_notification(notification_id: int):
    data = redis_client.hgetall(f"notification:{notification_id}")
    if not data:
        raise HTTPException(status_code=404, detail="Notification not found")
    return to_out(notification_id, data)
