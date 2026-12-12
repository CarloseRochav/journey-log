from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from journey_api.metrics.schemas import Aggregation, Name
from journey_api.schemas import ClientId, Number, RequestModel

Period = Literal["day", "week", "month"]
Direction = Literal["higher_is_better", "lower_is_better"]


class KpiIn(RequestModel):
    id: ClientId | None = None
    metric_id: UUID
    name: Name = ""
    period: Period
    agg: Aggregation
    target: Number
    direction: Direction


class KpiChanges(RequestModel):
    """An absent field keeps its value. Null clears name; others refuse it."""

    name: Name | None = None
    period: Period | None = None
    agg: Aggregation | None = None
    target: Number | None = None
    direction: Direction | None = None


class KpiOut(BaseModel):
    id: UUID
    metric_id: UUID
    name: str
    period: Period
    agg: Aggregation
    target: float
    direction: Direction


class KpiStatusOut(BaseModel):
    kpi_id: UUID
    metric_id: UUID
    period: Period
    period_start: date
    period_end: date
    agg: Aggregation
    # Null without samples, as are met and progress
    value: float | None
    samples: int
    target: float
    direction: Direction
    met: bool | None
    progress: float | None


class InvalidKpi(BaseModel):
    detail: Literal["invalid_kpi"]


class MetricArchived(BaseModel):
    detail: Literal["metric_archived"]
