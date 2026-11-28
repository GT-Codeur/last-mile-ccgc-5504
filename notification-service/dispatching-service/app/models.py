from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String

from .database import Base


def _now():
    return datetime.now(timezone.utc)


class Dispatch(Base):
    __tablename__ = "dispatches"

    id = Column(Integer, primary_key=True, index=True)
    parcel_id = Column(String(64), index=True, nullable=False)   # reference to Parcel Service (no cross-DB FK)
    driver_name = Column(String(255), nullable=False)
    vehicle = Column(String(100), nullable=False, default="")
    status = Column(String(20), nullable=False, default="ASSIGNED")
    created_at = Column(DateTime, default=_now, nullable=False)
    updated_at = Column(DateTime, default=_now, onupdate=_now, nullable=False)
