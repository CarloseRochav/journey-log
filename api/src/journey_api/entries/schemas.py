from datetime import date, datetime, time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from journey_api.schemas import NO_NUL, ClientId, Number, RequestModel, TimeOfDay

Title = Annotated[str, StringConstraints(max_length=200, pattern=NO_NUL)]
Body = Annotated[str, StringConstraints(max_length=100_000, pattern=NO_NUL)]
Tag = Annotated[str, StringConstraints(max_length=50, pattern=NO_NUL)]
Tags = Annotated[list[Tag], Field(max_length=50)]
# Metric id -> value. Null removes, an absent metric is untouched.
Values = Annotated[dict[UUID, Number | None], Field(max_length=200)]


class EntryIn(RequestModel):
    """The whole entry but its values: an absent title, body or tags becomes empty. When it is
    changed, an absent entry_time is kept, and null clears it."""

    entry_date: date
    entry_time: TimeOfDay | None = None
    title: Title = ""
    body: Body = ""
    tags: Tags = Field(default_factory=list[str])
    metrics: Values = Field(default_factory=dict[UUID, float | None])


class EntryCreate(EntryIn):
    id: ClientId | None = None


class LogIn(RequestModel):
    entry_date: date
    metrics: Values


class EntrySummary(BaseModel):
    id: UUID
    entry_date: date
    # Null is unknown
    entry_time: time | None
    title: str
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class EntryOut(EntrySummary):
    body: str
    metrics: dict[UUID, float]


class EntryPage(BaseModel):
    items: list[EntrySummary]
    # For the next request, or null on the last page
    next_cursor: str | None


class EntryCursor(BaseModel):
    """The last row of a page, inside the opaque cursor."""

    entry_date: date
    entry_time: TimeOfDay | None
    id: UUID


class EntryLocked(BaseModel):
    """An entry can be changed only on its own date, which itself cannot change."""

    detail: Literal["entry_locked"]


class InvalidValues(BaseModel):
    detail: Literal["unknown_metric", "invalid_value", "metric_archived"]
