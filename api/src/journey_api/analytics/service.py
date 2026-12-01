from datetime import date
from decimal import Decimal
from uuid import UUID

from psycopg import AsyncConnection

from journey_api.analytics.schemas import (
    CompareBucket,
    CompareOut,
    SeriesBucket,
    SeriesPoint,
    StreakOut,
    SummaryOut,
)
from journey_api.db import fetch_all, fetch_optional
from journey_api.metrics.schemas import Aggregation


async def series(
    conn: AsyncConnection,
    metric_id: UUID,
    bucket: SeriesBucket,
    start: date,
    end: date,
    agg: Aggregation | None,
) -> list[SeriesPoint] | None:
    points = await fetch_all(
        conn,
        SeriesPoint,
        "SELECT * FROM app.metric_series(%s, %s, %s, %s, %s)",
        metric_id,
        bucket,
        start,
        end,
        agg,
    )
    # A valid range has at least one bucket, so only an unknown metric has none
    return points or None


async def summary(
    conn: AsyncConnection, metric_id: UUID, start: date, end: date
) -> SummaryOut | None:
    return await fetch_optional(
        conn, SummaryOut, "SELECT * FROM app.metric_summary(%s, %s, %s)", metric_id, start, end
    )


async def streak(
    conn: AsyncConnection, metric_id: UUID, min_value: float | None
) -> StreakOut | None:
    # psycopg sends a float as float8, which is no numeric argument. A cast would round it to
    # 15 digits; repr is what JSON, and so the stored values, have.
    threshold = None if min_value is None else Decimal(repr(min_value))
    return await fetch_optional(
        conn, StreakOut, "SELECT * FROM app.metric_streak(%s, %s)", metric_id, threshold
    )


async def compare(
    conn: AsyncConnection,
    metric_id: UUID,
    bucket: CompareBucket,
    at: date | None,
    agg: Aggregation | None,
) -> CompareOut | None:
    return await fetch_optional(
        conn,
        CompareOut,
        "SELECT * FROM app.period_compare(%s, %s, %s, %s)",
        metric_id,
        bucket,
        at,
        agg,
    )
