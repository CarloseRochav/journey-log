from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from journey_api.schemas import NO_NUL, ClientId, Number, RequestModel

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
Name = Annotated[str, StringConstraints(max_length=100, pattern=NO_NUL)]
Unit = Annotated[str, StringConstraints(max_length=30, pattern=NO_NUL)]
Flag = Annotated[bool, Field(strict=True)]
Kind = Literal["number", "integer", "boolean", "scale", "duration"]
Aggregation = Literal["sum", "avg", "min", "max", "count"]


class MetricIn(RequestModel):
    id: ClientId | None = None
    # A blank name and a min above max are the database's job: invalid_metric
    key: Key
    name: Name
    unit: Unit = ""
    kind: Kind
    min: Number | None = None
    max: Number | None = None
    default_agg: Aggregation
    show_on_dashboard: Flag = True


class MetricChanges(RequestModel):
    """An absent field keeps its value. Null clears unit, min and max; others refuse it."""

    name: Name | None = None
    unit: Unit | None = None
    min: Number | None = None
    max: Number | None = None
    default_agg: Aggregation | None = None
    show_on_dashboard: Flag | None = None


class ArchivedIn(RequestModel):
    archived: Flag


class MetricOut(BaseModel):
    id: UUID
    key: str
    name: str
    unit: str
    kind: Kind
    min: float | None
    max: float | None
    default_agg: Aggregation
    archived: bool
    show_on_dashboard: bool


class KeyExists(BaseModel):
    detail: Literal["key_exists"]


class ValuesOutOfRange(BaseModel):
    detail: Literal["values_out_of_range"]


class InvalidMetric(BaseModel):
    detail: Literal["invalid_metric"]
