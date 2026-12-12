from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import StringConstraints

from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.schemas import NO_NUL, IdTaken, InvalidRequest, NotFound
from journey_api.study import note_service
from journey_api.study.schemas import (
    NoteCreate,
    NoteOut,
    NotePage,
    NoteUpdate,
    SearchHit,
    StaleNote,
    TopicArchived,
    TrashedIn,
    TrashPage,
    UnknownTopic,
)

router = APIRouter(
    prefix="/api/study",
    tags=["study"],
    dependencies=[Depends(current_user)],
    responses={status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED},
)

Limit = Annotated[int, Query(ge=1, le=100)]
SearchQuery = Annotated[str, StringConstraints(max_length=500, pattern=NO_NUL), Query()]
SearchLimit = Annotated[int, Query(ge=1, le=50)]


def found(note: NoteOut | None) -> NoteOut:
    """Another user's note is not found either: RLS hides it."""
    if note is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return note


@router.get(
    "/notes",
    responses={status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest}},
)
async def list_study_notes(
    conn: DbConn,
    topic_id: UUID,
    include_subtopics: bool = True,
    cursor: str | None = None,
    limit: Limit = 50,
) -> NotePage:
    """Live notes of a topic, newest first; an unknown topic has none."""
    return await note_service.page(conn, topic_id, include_subtopics, cursor, limit)


@router.get(
    "/search",
    responses={status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest}},
)
async def search_study_notes(
    conn: DbConn,
    q: SearchQuery = "",
    topic_id: UUID | None = None,
    limit: SearchLimit = 20,
) -> list[SearchHit]:
    """Live notes matching q, best first, optionally in a topic's live subtree.

    Quotes, "or" and -word work as on a search engine; accents are ignored. A query without a
    word to look for (empty, punctuation only, or only -words) answers an empty list.
    """
    return await note_service.search(conn, q, topic_id, limit)


@router.get(
    "/notes/{note_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)
async def get_study_note(note_id: UUID, conn: DbConn) -> NoteOut:
    return found(await note_service.get(conn, note_id))


@router.post(
    "/notes",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": TopicArchived | IdTaken},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | UnknownTopic},
    },
)
async def create_study_note(note: NoteCreate, conn: DbConn) -> NoteOut:
    return await note_service.create(conn, note)


@router.put(
    "/notes/{note_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_409_CONFLICT: {"model": StaleNote | TopicArchived},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest | UnknownTopic},
    },
)
async def update_study_note(note_id: UUID, note: NoteUpdate, conn: DbConn) -> NoteOut:
    return found(await note_service.update(conn, note_id, note))


@router.put(
    "/notes/{note_id}/trashed",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": NotFound},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest},
    },
)
async def trash_study_note(note_id: UUID, body: TrashedIn, conn: DbConn) -> NoteOut:
    """Trashing also purges notes trashed more than 30 days ago."""
    return found(await note_service.set_trashed(conn, note_id, body.trashed))


@router.get(
    "/trash",
    responses={status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": InvalidRequest}},
)
async def list_study_trash(conn: DbConn, cursor: str | None = None, limit: Limit = 50) -> TrashPage:
    return await note_service.trash_page(conn, cursor, limit)
