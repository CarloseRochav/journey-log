from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.kpis import service
from journey_api.kpis.schemas import (
    InvalidKpi,
    KpiChanges,
    KpiIn,
    KpiOut,
    KpiStatusOut,
    MetricArchived,
)
from journey_api.schemas import IdTaken, InvalidRequest, NotFound, PeriodDay, UnknownMetric

router = APIRouter(
    prefix="/api/kpis",
    tags=["kpis"],
    dependencies=[Depends(current_user)],
    responses={status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED},
)


@router.get("")
async def list_kpis(conn: DbConn) -> list[KpiOut]:
    return await service.kpis(conn)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": IdTaken},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": InvalidRequest | InvalidKpi | UnknownMetric | MetricArchived
        },
    },
)
async def create_kpi(kpi: KpiIn, conn: DbConn) -> KpiOut:
    return await service.create(conn, kpi)


@router.patch(
    "/{kpi_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidKpi},
    },
)
async def update_kpi(kpi_id: UUID, changes: KpiChanges, conn: DbConn) -> KpiOut:
    kpi = await service.update(conn, kpi_id, changes)
    if kpi is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return kpi


@router.delete(
    "/{kpi_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)
async def delete_kpi(kpi_id: UUID, conn: DbConn) -> None:
    if not await service.delete(conn, kpi_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")


@router.get(
    "/{kpi_id}/status",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)
async def get_kpi_status(kpi_id: UUID, conn: DbConn, at: PeriodDay = None) -> KpiStatusOut:
    kpi_status = await service.status(conn, kpi_id, at)
    if kpi_status is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return kpi_status
