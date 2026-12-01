from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from journey_api.analytics import service
from journey_api.analytics.schemas import (
    CompareBucket,
    CompareOut,
    InvalidRange,
    SeriesBucket,
    SeriesPoint,
    StreakOut,
    SummaryOut,
)
from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.metrics.schemas import Aggregation
from journey_api.schemas import InvalidRequest, NotFound, PeriodDay

router = APIRouter(
    prefix="/api/metrics/{metric_id}",
    tags=["analytics"],
    dependencies=[Depends(current_user)],
    responses={
        status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED,
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)

Start = Annotated[date, Query(alias="from")]
End = Annotated[date, Query(alias="to")]


@router.get(
    "/series",
    responses={status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidRange}},
)
async def get_metric_series(
    metric_id: UUID,
    conn: DbConn,
    bucket: SeriesBucket,
    start: Start,
    end: End,
    agg: Aggregation | None = None,
) -> list[SeriesPoint]:
    points = await service.series(conn, metric_id, bucket, start, end, agg)
    if points is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return points


@router.get(
    "/summary",
    responses={status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidRange}},
)
async def get_metric_summary(metric_id: UUID, conn: DbConn, start: Start, end: End) -> SummaryOut:
    summary = await service.summary(conn, metric_id, start, end)
    if summary is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return summary


@router.get("/streak")
async def get_metric_streak(
    metric_id: UUID,
    conn: DbConn,
    min_value: Annotated[float | None, Query(allow_inf_nan=False)] = None,
) -> StreakOut:
    streak = await service.streak(conn, metric_id, min_value)
    if streak is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return streak


@router.get("/compare")
async def get_metric_compare(
    metric_id: UUID,
    conn: DbConn,
    bucket: CompareBucket,
    at: PeriodDay = None,
    agg: Aggregation | None = None,
) -> CompareOut:
    comparison = await service.compare(conn, metric_id, bucket, at, agg)
    if comparison is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return comparison
