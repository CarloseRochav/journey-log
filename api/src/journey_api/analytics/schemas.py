from datetime import date
from typing import Literal

from pydantic import BaseModel

SeriesBucket = Literal["day", "week", "month"]
CompareBucket = Literal["week", "month"]


class SeriesPoint(BaseModel):
    bucket_start: date
    # Null in an empty bucket
    value: float | None
    samples: int


class SummaryOut(BaseModel):
    samples: int
    total: float | None
    avg: float | None
    min: float | None
    max: float | None
    latest_date: date | None
    latest_value: float | None


class StreakOut(BaseModel):
    current_days: int
    longest_days: int
    last_day: date | None


class CompareOut(BaseModel):
    current_start: date
    current_end: date
    current_value: float | None
    current_samples: int
    previous_start: date
    previous_end: date
    previous_value: float | None
    previous_samples: int
    delta: float | None
    pct_change: float | None


class InvalidRange(BaseModel):
    detail: Literal["invalid_range"]
