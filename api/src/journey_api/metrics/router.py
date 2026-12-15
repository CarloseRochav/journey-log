from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.metrics import service
from journey_api.metrics.schemas import (
    ArchivedIn,
    InvalidMetric,
    KeyExists,
    MetricChanges,
    MetricIn,
    MetricOut,
    ValuesOutOfRange,
)
from journey_api.schemas import IdTaken, InvalidRequest, NotFound

router = APIRouter(
    prefix="/api/metrics",
    tags=["metrics"],
    dependencies=[Depends(current_user)],
    responses={status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED},
)


@router.get("")
async def list_metrics(conn: DbConn, include_archived: bool = False) -> list[MetricOut]:
    return await service.metrics(conn, include_archived)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": KeyExists | IdTaken},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidMetric},
    },
)
async def define_metric(metric: MetricIn, conn: DbConn) -> MetricOut:
    return await service.define(conn, metric)


@router.patch(
    "/{metric_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": ValuesOutOfRange},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidMetric},
    },
)
async def update_metric(metric_id: UUID, changes: MetricChanges, conn: DbConn) -> MetricOut:
    metric = await service.update(conn, metric_id, changes)
    if metric is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return metric


@router.put("/{metric_id}/archived", responses={status.HTTP_404_NOT_FOUND: {"model": NotFound}})
async def archive_metric(metric_id: UUID, body: ArchivedIn, conn: DbConn) -> MetricOut:
    metric = await service.archive(conn, metric_id, body.archived)
    if metric is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return metric
