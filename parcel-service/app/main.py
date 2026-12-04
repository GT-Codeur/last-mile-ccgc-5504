import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import List, Optional

from bson import ObjectId
from fastapi import FastAPI, HTTPException, Query, status
from prometheus_client import Counter
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from . import notifier, observability, schemas
from .database import client, parcels

SERVICE = "parcel-service"
observability.setup_logging(SERVICE)
logger = logging.getLogger(__name__)

# Business metrics (the HTTP metrics come from observability.instrument)
PARCELS_CREATED = Counter("parcelflow_parcels_created_total", "Parcels registered")
PARCEL_STATUS_CHANGES = Counter(
    "parcelflow_parcel_status_changes_total", "Parcel status changes, by new status", ["status"]
)

# Allowed status changes (a simple state machine)
TRANSITIONS = {
    "CREATED": {"DISPATCHED", "CANCELLED"},
    "DISPATCHED": {"IN_TRANSIT", "CANCELLED"},
    "IN_TRANSIT": {"OUT_FOR_DELIVERY"},
    "OUT_FOR_DELIVERY": {"DELIVERED", "DELIVERY_FAILED"},
    "DELIVERY_FAILED": {"OUT_FOR_DELIVERY", "CANCELLED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    parcels.create_index("tracking_number", unique=True)
    yield


app = FastAPI(title="Parcel Service", version="1.0.0", lifespan=lifespan)
observability.instrument(app)


def now_utc() -> datetime:
    """Current UTC time, truncated to milliseconds: the precision MongoDB stores.
    So the value the API returns right after a write is the same one it returns on every later read."""
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def as_utc(value: datetime) -> datetime:
    """MongoDB keeps dates in UTC but may return them without a time zone: say it is UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def to_out(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "tracking_number": doc["tracking_number"],
        "sender_name": doc["sender_name"],
        "recipient_name": doc["recipient_name"],
        "recipient_email": doc["recipient_email"],
        "delivery_address": doc["delivery_address"],
        "weight_kg": doc["weight_kg"],
        "status": doc["status"],
        "history": [{**h, "timestamp": as_utc(h["timestamp"])} for h in doc["history"]],
        "created_at": as_utc(doc["created_at"]),
    }


def parse_id(parcel_id: str) -> ObjectId:
    if not ObjectId.is_valid(parcel_id):
        raise HTTPException(status_code=404, detail="Parcel not found")
    return ObjectId(parcel_id)


# ---------- Health ----------
@app.get("/health", tags=["health"])
def health():
    """Liveness: the process is up."""
    return {"status": "ok", "service": SERVICE}


@app.get("/ready", tags=["health"])
def ready():
    """Readiness: MongoDB answers."""
    try:
        client.admin.command("ping")
    except Exception:
        raise HTTPException(status_code=503, detail="Database not reachable")
    return {"status": "ready"}


# ---------- Parcels ----------
@app.post("/parcels", response_model=schemas.ParcelOut, status_code=status.HTTP_201_CREATED, tags=["parcels"])
def create_parcel(payload: schemas.ParcelCreate):
    now = now_utc()
    doc = payload.model_dump()
    doc.update(
        status="CREATED",
        history=[{"status": "CREATED", "note": "Parcel registered", "timestamp": now}],
        created_at=now,
    )
    for _ in range(5):
        doc["tracking_number"] = "PCL-" + secrets.token_hex(4).upper()
        try:
            result = parcels.insert_one(doc)
            break
        except DuplicateKeyError:
            doc.pop("_id", None)
    else:
        raise HTTPException(status_code=500, detail="Could not generate a tracking number")
    doc["_id"] = result.inserted_id
    PARCELS_CREATED.inc()
    logger.info(
        "parcel created", extra={"parcel_id": str(doc["_id"]), "tracking_number": doc["tracking_number"]}
    )
    notifier.notify_status_change(doc)
    return to_out(doc)


@app.get("/parcels", response_model=List[schemas.ParcelOut], tags=["parcels"])
def list_parcels(
    parcel_status: Optional[str] = Query(default=None, alias="status"),
    skip: int = 0,
    limit: int = 50,
):
    query = {"status": parcel_status} if parcel_status else {}
    cursor = parcels.find(query).sort("created_at", -1).skip(max(skip, 0)).limit(min(limit, 200))
    return [to_out(d) for d in cursor]


@app.get("/parcels/track/{tracking_number}", response_model=schemas.ParcelOut, tags=["parcels"])
def track_parcel(tracking_number: str):
    doc = parcels.find_one({"tracking_number": tracking_number.upper()})
    if not doc:
        raise HTTPException(status_code=404, detail="Parcel not found")
    return to_out(doc)


@app.get("/parcels/{parcel_id}", response_model=schemas.ParcelOut, tags=["parcels"])
def get_parcel(parcel_id: str):
    doc = parcels.find_one({"_id": parse_id(parcel_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Parcel not found")
    return to_out(doc)


@app.patch("/parcels/{parcel_id}/status", response_model=schemas.ParcelOut, tags=["parcels"])
def update_status(parcel_id: str, payload: schemas.StatusUpdate):
    """Change the status (called by the Dispatching Service). Sends a notification."""
    oid = parse_id(parcel_id)
    doc = parcels.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Parcel not found")

    new_status = payload.status.value
    if new_status not in TRANSITIONS[doc["status"]]:
        raise HTTPException(
            status_code=409, detail=f"Cannot change status from {doc['status']} to {new_status}"
        )

    entry = {"status": new_status, "note": payload.note, "timestamp": now_utc()}
    # The status in the filter makes sure nobody changed the parcel in between
    updated = parcels.find_one_and_update(
        {"_id": oid, "status": doc["status"]},
        {"$set": {"status": new_status}, "$push": {"history": entry}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="Parcel was changed by someone else, try again")

    PARCEL_STATUS_CHANGES.labels(status=new_status).inc()
    logger.info(
        "parcel status changed",
        extra={
            "parcel_id": parcel_id,
            "tracking_number": updated["tracking_number"],
            "from_status": doc["status"],
            "to_status": new_status,
        },
    )
    notifier.notify_status_change(updated, payload.note)
    return to_out(updated)
