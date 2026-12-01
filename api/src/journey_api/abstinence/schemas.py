from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from journey_api.schemas import NO_NUL, RequestModel

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=NO_NUL),
]
Note = Annotated[str, StringConstraints(max_length=1000, pattern=NO_NUL)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500, pattern=NO_NUL)]
Active = Annotated[bool, Field(strict=True)]


class TrackerIn(RequestModel):
    name: Name
    started_on: date
    active: Active = True
    craving_metric_id: UUID | None = None


class TrackerChanges(RequestModel):
    """An absent field keeps its value. Null does too, but clears craving_metric_id."""

    name: Name | None = None
    started_on: date | None = None
    active: Active | None = None
    craving_metric_id: UUID | None = None


class TrackerOut(BaseModel):
    id: UUID
    name: str
    started_on: date
    active: bool
    craving_metric_id: UUID | None


class StatusOut(BaseModel):
    started_on: date
    current_days: int
    longest_days: int
    lapses: int
    last_lapse_on: date | None


class LapseIn(RequestModel):
    lapse_on: date
    note: Note = ""


class LapseChanges(RequestModel):
    """An absent field, or null, keeps its value. An empty note clears it."""

    lapse_on: date | None = None
    note: Note | None = None


class VoidIn(RequestModel):
    reason: Reason | None = None


class LapseOut(BaseModel):
    id: UUID
    tracker_id: UUID
    lapse_on: date
    note: str
    created_at: datetime
    voided_at: datetime | None
    void_reason: str | None


class TrackerExists(BaseModel):
    detail: Literal["tracker_exists"]


class LapseBeforeStart(BaseModel):
    detail: Literal["lapse_before_start"]


class DateInFuture(BaseModel):
    detail: Literal["date_in_future"]


class UndoExpired(BaseModel):
    detail: Literal["undo_expired"]
