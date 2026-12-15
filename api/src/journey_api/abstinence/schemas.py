from datetime import date, datetime, time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from journey_api.schemas import NO_NUL, ClientId, RequestModel

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=NO_NUL),
]
Note = Annotated[str, StringConstraints(max_length=1000, pattern=NO_NUL)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500, pattern=NO_NUL)]
Active = Annotated[bool, Field(strict=True)]


def _whole_minute(value: time) -> time:
    # The column keeps minutes; an offset would not be the user's time zone
    if value.second or value.microsecond or value.tzinfo is not None:
        raise ValueError("a time of day in hours and minutes, without seconds or offset")
    return value


# The time of day of a lapse, in the user's time zone like lapse_on
LapseTime = Annotated[time, AfterValidator(_whole_minute)]


class TrackerIn(RequestModel):
    id: ClientId | None = None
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
    id: ClientId | None = None
    lapse_on: date
    lapse_time: LapseTime | None = None
    note: Note = ""


class LapseChanges(RequestModel):
    """An absent field keeps its value. Null does too, but clears lapse_time. An empty note
    clears it."""

    lapse_on: date | None = None
    lapse_time: LapseTime | None = None
    note: Note | None = None


class VoidIn(RequestModel):
    reason: Reason | None = None


class LapseOut(BaseModel):
    id: UUID
    tracker_id: UUID
    lapse_on: date
    lapse_time: time | None
    note: str
    created_at: datetime
    voided_at: datetime | None
    void_reason: str | None


class RunOut(BaseModel):
    """A run without a lapse. ended_* are null for the current run; minutes is null unless
    both ends have a time."""

    started_on: date
    started_time: time | None
    started_by: UUID | None
    ended_on: date | None
    ended_time: time | None
    ended_by: UUID | None
    days: int
    minutes: int | None
    is_current: bool
    is_longest: bool


class TrackerExists(BaseModel):
    detail: Literal["tracker_exists"]


class LapseBeforeStart(BaseModel):
    detail: Literal["lapse_before_start"]


class DateInFuture(BaseModel):
    detail: Literal["date_in_future"]


class TimeInFuture(BaseModel):
    detail: Literal["time_in_future"]


class UndoExpired(BaseModel):
    detail: Literal["undo_expired"]
