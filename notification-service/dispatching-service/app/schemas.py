from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class DispatchCreate(BaseModel):
    parcel_id: str = Field(min_length=1, max_length=64)
    driver_name: str = Field(min_length=1, max_length=255)
    vehicle: str = Field(default="", max_length=100)


class DispatchUpdateStatus(str, Enum):
    IN_TRANSIT = "IN_TRANSIT"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class DispatchStatusUpdate(BaseModel):
    status: DispatchUpdateStatus
    note: str = Field(default="", max_length=500)


class DispatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parcel_id: str
    driver_name: str
    vehicle: str
    status: str
    created_at: datetime
    updated_at: datetime
