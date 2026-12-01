"""What the schemas of several packages share."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# Postgres text cannot hold NUL; Pydantic rejects lone surrogates itself
NO_NUL = r"^[^\x00]*$"

# Strict: neither "1" nor true is a number
Number = Annotated[float, Field(strict=True, allow_inf_nan=False)]

# A day in a query whose period is wanted, or null for today. Around the first and last years
# of a date, the first or last day of a period is not one Python can hold.
PeriodDay = Annotated[date | None, Field(ge=date(2, 1, 1), le=date(9998, 12, 31))]


class RequestModel(BaseModel):
    """Refuses unknown fields, so a misspelled one is not silently dropped."""

    model_config = ConfigDict(extra="forbid")


class NotFound(BaseModel):
    detail: Literal["not_found"]


class UnknownMetric(BaseModel):
    detail: Literal["unknown_metric"]


class InvalidField(BaseModel):
    type: str
    loc: list[str | int]
    msg: str


# What main.validation_error sends
class InvalidRequest(BaseModel):
    detail: list[InvalidField]
