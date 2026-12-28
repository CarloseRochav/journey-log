"""What the schemas of several packages share."""

from datetime import date, time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

# Postgres text cannot hold NUL; Pydantic rejects lone surrogates itself
NO_NUL = r"^[^\x00]*$"

# Strict: neither "1" nor true is a number
Number = Annotated[float, Field(strict=True, allow_inf_nan=False)]

# A day in a query whose period is wanted, or null for today. Around the first and last years
# of a date, the first or last day of a period is not one Python can hold.
PeriodDay = Annotated[date | None, Field(ge=date(2, 1, 1), le=date(9998, 12, 31))]


def _not_nil(value: UUID) -> UUID:
    if value.int == 0:
        raise ValueError("The nil UUID is not an id")
    return value


# The id of a record a create makes, made by the client so a retry finds the row of its first
# attempt (spec 09). Absent: the database makes one.
ClientId = Annotated[UUID, AfterValidator(_not_nil)]


def _whole_minute(value: time) -> time:
    # The columns keep minutes; an offset would not be the user's time zone
    if value.second or value.microsecond or value.tzinfo is not None:
        raise ValueError("a time of day in hours and minutes, without seconds or offset")
    return value


# In the user's time zone, like the date beside it
TimeOfDay = Annotated[time, AfterValidator(_whole_minute)]


class RequestModel(BaseModel):
    """Refuses unknown fields, so a misspelled one is not silently dropped."""

    model_config = ConfigDict(extra="forbid")


class NotFound(BaseModel):
    detail: Literal["not_found"]


class IdTaken(BaseModel):
    """A create's id that another user's record has. Nothing about that record."""

    detail: Literal["id_taken"]


class UnknownMetric(BaseModel):
    detail: Literal["unknown_metric"]


class InvalidField(BaseModel):
    type: str
    loc: list[str | int]
    msg: str


# What main.validation_error sends
class InvalidRequest(BaseModel):
    detail: list[InvalidField]
