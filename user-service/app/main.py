import logging
from contextlib import asynccontextmanager
from typing import List

import jwt
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import Counter
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, observability, schemas, security
from .database import Base, engine, get_db

SERVICE = "user-service"
observability.setup_logging(SERVICE)
logger = logging.getLogger(__name__)

# Business metrics (the HTTP metrics come from observability.instrument)
USERS_REGISTERED = Counter("parcelflow_users_registered_total", "Accounts created")
LOGINS = Counter("parcelflow_logins_total", "Login attempts, by result", ["result"])
for _result in ("success", "failure"):
    LOGINS.labels(result=_result)  # so both series exist (at 0) before the first login


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="User Service", version="1.0.0", lifespan=lifespan)
observability.instrument(app)
bearer_scheme = HTTPBearer()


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


# ---------- Users ----------
@app.post("/users", response_model=schemas.UserOut, status_code=status.HTTP_201_CREATED, tags=["users"])
def create_user(payload: schemas.UserCreate, db: Session = Depends(get_db)):
    email = payload.email.lower()
    if db.query(models.User).filter(models.User.email == email).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    user = models.User(
        email=email,
        full_name=payload.full_name,
        password_hash=security.hash_password(payload.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")
    db.refresh(user)
    USERS_REGISTERED.inc()
    logger.info("user registered", extra={"user_id": user.id})
    return user


@app.get("/users", response_model=List[schemas.UserOut], tags=["users"])
def list_users(skip: int = 0, limit: int = 50, db: Session = Depends(get_db)):
    return db.query(models.User).order_by(models.User.id).offset(skip).limit(min(limit, 200)).all()


@app.get("/users/{user_id}", response_model=schemas.UserOut, tags=["users"])
def get_user(user_id: int, db: Session = Depends(get_db)):
    user = db.get(models.User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@app.put("/users/{user_id}", response_model=schemas.UserOut, tags=["users"])
def update_user(user_id: int, payload: schemas.UserUpdate, db: Session = Depends(get_db)):
    user = db.get(models.User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.password is not None:
        user.password_hash = security.hash_password(payload.password)
    db.commit()
    db.refresh(user)
    return user


@app.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["users"])
def delete_user(user_id: int, db: Session = Depends(get_db)):
    user = db.get(models.User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    db.delete(user)
    db.commit()


# ---------- Authentication ----------
@app.post("/auth/login", response_model=schemas.Token, tags=["auth"])
def login(payload: schemas.LoginRequest, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == payload.email.lower()).first()
    if not user or not security.verify_password(payload.password, user.password_hash):
        LOGINS.labels(result="failure").inc()
        logger.warning("login failed")  # no e-mail in the logs: it is personal data
        raise HTTPException(status_code=401, detail="Invalid email or password")
    LOGINS.labels(result="success").inc()
    logger.info("login succeeded", extra={"user_id": user.id})
    return schemas.Token(access_token=security.create_access_token(user.id, user.email))


@app.get("/auth/me", response_model=schemas.UserOut, tags=["auth"])
def me(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    try:
        claims = security.decode_access_token(credentials.credentials)
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = db.get(models.User, int(claims["sub"]))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user
