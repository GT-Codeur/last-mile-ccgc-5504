from datetime import datetime
from enum import Enum
from typing import List

from pydantic import BaseModel, Field

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class ParcelStatus(str, Enum):
    CREATED = "CREATED"
    DISPATCHED = "DISPATCHED"
    IN_TRANSIT = "IN_TRANSIT"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    DELIVERY_FAILED = "DELIVERY_FAILED"
    CANCELLED = "CANCELLED"


class ParcelCreate(BaseModel):
    sender_name: str = Field(min_length=1, max_length=255)
    recipient_name: str = Field(min_length=1, max_length=255)
    recipient_email: str = Field(pattern=EMAIL_PATTERN, max_length=255)
    delivery_address: str = Field(min_length=1, max_length=500)
    weight_kg: float = Field(gt=0, le=1000)


class StatusUpdate(BaseModel):
    status: ParcelStatus
    note: str = Field(default="", max_length=500)


class HistoryEntry(BaseModel):
    status: str
    note: str
    timestamp: datetime


class ParcelOut(BaseModel):
    id: str
    tracking_number: str
    sender_name: str
    recipient_name: str
    recipient_email: str
    delivery_address: str
    weight_kg: float
    status: str
    history: List[HistoryEntry]
    created_at: datetime
