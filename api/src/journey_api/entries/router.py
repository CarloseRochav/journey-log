from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.entries import service
from journey_api.entries.schemas import (
    EntryCreate,
    EntryIn,
    EntryLocked,
    EntryOut,
    EntryPage,
    InvalidValues,
    LogIn,
    RevisionOut,
    Tag,
)
from journey_api.schemas import IdTaken, InvalidRequest, NotFound

router = APIRouter(
    prefix="/api",
    tags=["entries"],
    dependencies=[Depends(current_user)],
    responses={status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED},
)


@router.get("/entries")
async def list_entries(
    conn: DbConn,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    tag: Tag | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> EntryPage:
    return await service.page(conn, start, end, tag, cursor, limit)


@router.post(
    "/entries",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": IdTaken},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidValues},
    },
)
async def create_entry(entry: EntryCreate, conn: DbConn) -> EntryOut:
    return await service.create(conn, entry)


@router.post(
    "/entries/log",
    responses={
        status.HTTP_409_CONFLICT: {"model": EntryLocked},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidValues},
    },
)
async def log_entry(body: LogIn, conn: DbConn) -> EntryOut:
    return await service.log(conn, body)


@router.get("/entries/log")
async def get_log_entry(day: Annotated[date, Query(alias="date")], conn: DbConn) -> EntryOut | None:
    """The date's quick log entry, or null."""
    return await service.log_entry(conn, day)


@router.get("/entries/{entry_id}", responses={status.HTTP_404_NOT_FOUND: {"model": NotFound}})
async def get_entry(entry_id: UUID, conn: DbConn) -> EntryOut:
    entry = await service.get(conn, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return entry


@router.get(
    "/entries/{entry_id}/revisions",
    responses={status.HTTP_404_NOT_FOUND: {"model": NotFound}},
    # A field that did not change is absent, not null
    response_model_exclude_unset=True,
)
async def list_entry_revisions(entry_id: UUID, conn: DbConn) -> list[RevisionOut]:
    """What was changed in the entry, newest first."""
    revisions = await service.revisions(conn, entry_id)
    if revisions is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return revisions


@router.put(
    "/entries/{entry_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": EntryLocked},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | InvalidValues},
    },
)
async def update_entry(entry_id: UUID, entry: EntryIn, conn: DbConn) -> EntryOut:
    updated = await service.update(conn, entry_id, entry)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return updated


@router.delete(
    "/entries/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={status.HTTP_404_NOT_FOUND: {"model": NotFound}},
)
async def delete_entry(entry_id: UUID, conn: DbConn) -> None:
    if not await service.delete(conn, entry_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")


@router.get("/tags")
async def list_tags(conn: DbConn) -> list[str]:
    return await service.tags(conn)
