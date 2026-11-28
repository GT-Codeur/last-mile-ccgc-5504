from typing import Optional

from pydantic import BaseModel, Field

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class NotificationCreate(BaseModel):
    recipient: str = Field(pattern=EMAIL_PATTERN, max_length=255)
    subject: str = Field(min_length=1, max_length=255)
    message: str = Field(min_length=1, max_length=5000)


class NotificationOut(BaseModel):
    id: int
    recipient: str
    subject: str
    message: str
    status: str
    error: Optional[str] = None
    created_at: str
