from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from journey_api.abstinence import service
from journey_api.abstinence.schemas import (
    DateInFuture,
    LapseBeforeStart,
    LapseChanges,
    LapseIn,
    LapseOut,
    RunOut,
    StatusOut,
    TimeInFuture,
    TrackerChanges,
    TrackerExists,
    TrackerIn,
    TrackerOut,
    UndoExpired,
    VoidIn,
)
from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.schemas import IdTaken, InvalidRequest, NotFound, UnknownMetric

router = APIRouter(
    prefix="/api/abstinence",
    tags=["abstinence"],
    dependencies=[Depends(current_user)],
    responses={status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED},
)


@router.get("/trackers")
async def list_trackers(conn: DbConn) -> list[TrackerOut]:
    return await service.trackers(conn)


@router.post(
    "/trackers",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": TrackerExists | IdTaken},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": InvalidRequest | DateInFuture | UnknownMetric
        },
    },
)
async def create_tracker(tracker: TrackerIn, conn: DbConn) -> TrackerOut:
    return await service.create_tracker(conn, tracker)


@router.patch(
    "/trackers/{tracker_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": TrackerExists | LapseBeforeStart},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": InvalidRequest | DateInFuture | UnknownMetric
        },
    },
)
async def update_tracker(tracker_id: UUID, changes: TrackerChanges, conn: DbConn) -> TrackerOut:
    tracker = await service.update_tracker(conn, tracker_id, changes)
    if tracker is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return tracker


@router.get(
    "/trackers/{tracker_id}/status",
    responses={status.HTTP_404_NOT_FOUND: {"model": NotFound}},
)
async def get_tracker_status(tracker_id: UUID, conn: DbConn) -> StatusOut:
    tracker_status = await service.status(conn, tracker_id)
    if tracker_status is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return tracker_status


@router.get(
    "/trackers/{tracker_id}/lapses",
    responses={status.HTTP_404_NOT_FOUND: {"model": NotFound}},
)
async def list_lapses(tracker_id: UUID, conn: DbConn, voided: bool = False) -> list[LapseOut]:
    lapses = await service.lapses(conn, tracker_id, voided)
    if lapses is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return lapses


@router.get(
    "/trackers/{tracker_id}/runs",
    responses={status.HTTP_404_NOT_FOUND: {"model": NotFound}},
)
async def list_runs(tracker_id: UUID, conn: DbConn) -> list[RunOut]:
    runs = await service.runs(conn, tracker_id)
    if runs is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return runs


@router.post(
    "/trackers/{tracker_id}/lapses",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": LapseBeforeStart | IdTaken},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": InvalidRequest | DateInFuture | TimeInFuture
        },
    },
)
async def create_lapse(tracker_id: UUID, lapse: LapseIn, conn: DbConn) -> LapseOut:
    created = await service.create_lapse(conn, tracker_id, lapse)
    if created is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return created


@router.patch(
    "/lapses/{lapse_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": LapseBeforeStart},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": InvalidRequest | DateInFuture | TimeInFuture
        },
    },
)
async def update_lapse(lapse_id: UUID, changes: LapseChanges, conn: DbConn) -> LapseOut:
    lapse = await service.update_lapse(conn, lapse_id, changes)
    if lapse is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return lapse


@router.post(
    "/lapses/{lapse_id}/void",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)
async def void_lapse(lapse_id: UUID, body: VoidIn, conn: DbConn) -> LapseOut:
    lapse = await service.void(conn, lapse_id, body.reason)
    if lapse is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return lapse


@router.post(
    "/lapses/{lapse_id}/unvoid",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": LapseBeforeStart},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": InvalidRequest | DateInFuture | TimeInFuture
        },
    },
)
async def unvoid_lapse(lapse_id: UUID, conn: DbConn) -> LapseOut:
    lapse = await service.unvoid(conn, lapse_id)
    if lapse is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return lapse


@router.post(
    "/lapses/{lapse_id}/undo",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": UndoExpired},
    },
)
async def undo_lapse(lapse_id: UUID, conn: DbConn) -> None:
    if not await service.undo(conn, lapse_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
