import logging
from contextlib import asynccontextmanager
from typing import List, Optional

import requests
from fastapi import Depends, FastAPI, HTTPException, status
from prometheus_client import Counter
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import clients, models, observability, schemas
from .database import Base, engine, get_db

SERVICE = "dispatching-service"
observability.setup_logging(SERVICE)
logger = logging.getLogger(__name__)

# Business metrics (the HTTP metrics come from observability.instrument)
DISPATCHES_CREATED = Counter("parcelflow_dispatches_created_total", "Parcels assigned to a driver")
DISPATCH_STATUS_CHANGES = Counter(
    "parcelflow_dispatch_status_changes_total", "Delivery status changes, by new status", ["status"]
)
PARCEL_SERVICE_UNAVAILABLE = Counter(
    "parcelflow_parcel_service_unavailable_total", "Calls to the Parcel Service that failed (down or timeout)"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Dispatching Service", version="1.0.0", lifespan=lifespan)
observability.instrument(app)


# ---------- Health ----------
@app.get("/health", tags=["health"])
def health():
    """Liveness: the process is up."""
    return {"status": "ok", "service": SERVICE}


@app.get("/ready", tags=["health"])
def ready(db: Session = Depends(get_db)):
    """Readiness: the database answers."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(status_code=503, detail="Database not reachable")
    return {"status": "ready"}


# ---------- Dispatches ----------
@app.post("/dispatches", response_model=schemas.DispatchOut, status_code=status.HTTP_201_CREATED, tags=["dispatches"])
def create_dispatch(payload: schemas.DispatchCreate, db: Session = Depends(get_db)):
    """Assign a parcel to a driver. The parcel must exist and still be CREATED."""
    try:
        parcel = clients.get_parcel(payload.parcel_id)
        if parcel is None:
            raise HTTPException(status_code=404, detail="Parcel not found")
        if parcel["status"] != "CREATED":
            raise HTTPException(status_code=409, detail=f"Parcel is already {parcel['status']}")

        dispatch = models.Dispatch(
            parcel_id=payload.parcel_id, driver_name=payload.driver_name, vehicle=payload.vehicle, status="ASSIGNED"
        )
        db.add(dispatch)
        db.flush()
        # Update the parcel through the Parcel Service API. If this fails, nothing is saved.
        clients.update_parcel_status(payload.parcel_id, "ASSIGNED", f"Assigned to {payload.driver_name}")
        db.commit()
    except clients.ParcelNotFound:
        db.rollback()
        raise HTTPException(status_code=404, detail="Parcel not found")
    except clients.InvalidTransition as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=exc.detail)
    except requests.RequestException as exc:
        db.rollback()
        PARCEL_SERVICE_UNAVAILABLE.inc()
        logger.warning("parcel service unavailable", extra={"parcel_id": payload.parcel_id, "error": str(exc)})
        raise HTTPException(status_code=503, detail="Parcel Service is unavailable")
    db.refresh(dispatch)
    DISPATCHES_CREATED.inc()
    logger.info("dispatch created", extra={"dispatch_id": dispatch.id, "parcel_id": dispatch.parcel_id})
    return dispatch


@app.get("/dispatches", response_model=List[schemas.DispatchOut], tags=["dispatches"])
def list_dispatches(
    driver_name: Optional[str] = None,
    parcel_id: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
):
    query = db.query(models.Dispatch)
    if driver_name:
        query = query.filter(models.Dispatch.driver_name == driver_name)
    if parcel_id:
        query = query.filter(models.Dispatch.parcel_id == parcel_id)
    return query.order_by(models.Dispatch.id).offset(max(skip, 0)).limit(min(limit, 200)).all()


@app.get("/dispatches/{dispatch_id}", response_model=schemas.DispatchOut, tags=["dispatches"])
def get_dispatch(dispatch_id: int, db: Session = Depends(get_db)):
    dispatch = db.get(models.Dispatch, dispatch_id)
    if not dispatch:
        raise HTTPException(status_code=404, detail="Dispatch not found")
    return dispatch


@app.patch("/dispatches/{dispatch_id}/status", response_model=schemas.DispatchOut, tags=["dispatches"])
def update_dispatch_status(dispatch_id: int, payload: schemas.DispatchStatusUpdate, db: Session = Depends(get_db)):
    """Move a delivery forward. The Parcel Service checks the change is allowed and notifies the customer."""
    dispatch = db.get(models.Dispatch, dispatch_id)
    if not dispatch:
        raise HTTPException(status_code=404, detail="Dispatch not found")
    new_status = payload.status.value
    try:
        clients.update_parcel_status(dispatch.parcel_id, new_status, payload.note)
    except clients.ParcelNotFound:
        raise HTTPException(status_code=404, detail="Parcel no longer exists")
    except clients.InvalidTransition as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    except requests.RequestException as exc:
        PARCEL_SERVICE_UNAVAILABLE.inc()
        logger.warning("parcel service unavailable", extra={"parcel_id": dispatch.parcel_id, "error": str(exc)})
        raise HTTPException(status_code=503, detail="Parcel Service is unavailable")
    old_status = dispatch.status
    dispatch.status = new_status
    db.commit()
    db.refresh(dispatch)
    DISPATCH_STATUS_CHANGES.labels(status=new_status).inc()
    logger.info(
        "dispatch status changed",
        extra={"dispatch_id": dispatch.id, "parcel_id": dispatch.parcel_id, "from_status": old_status, "to_status": new_status},
    )
    return dispatch
