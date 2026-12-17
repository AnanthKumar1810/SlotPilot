from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field


def require_timestamp(value):
    if isinstance(value, datetime) or (
        isinstance(value, str) and len(value) > 10 and value[10] in "Tt "
    ):
        return value
    raise ValueError("Use an ISO 8601 date and time with UTC offset")


Timestamp = Annotated[AwareDatetime, BeforeValidator(require_timestamp)]


class Interval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts_at: Timestamp
    ends_at: Timestamp


class Booking(Interval):
    title: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")
    member_ids: list[UUID] = Field(default_factory=list, max_length=50)


class Appointment(Booking):
    id: UUID
    organizer_id: UUID
    cancelled: bool


class Member(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: UUID


class Window(Interval):
    member_ids: list[UUID] = Field(default_factory=list, max_length=50)
    duration_minutes: int = Field(default=30, strict=True, ge=1, le=1440)
    limit: int = Field(default=5, strict=True, ge=1, le=20)


class Options(BaseModel):
    available: bool
    slots: list[Interval]
