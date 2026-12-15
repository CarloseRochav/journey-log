import base64
import binascii
import json
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from journey_api.db import fetch_all, fetch_one, fetch_optional
from journey_api.study.schemas import (
    NoteCreate,
    NoteCursor,
    NoteOut,
    NotePage,
    NoteSummary,
    NoteUpdate,
    SearchHit,
    TrashCursor,
    TrashedNote,
    TrashPage,
)


def encode_cursor(cursor: BaseModel) -> str:
    """Opaque to the client: base64url JSON of the last row's sort key."""
    return base64.urlsafe_b64encode(cursor.model_dump_json().encode()).decode().rstrip("=")


def decode_cursor[Cursor: BaseModel](value: str | None, model: type[Cursor]) -> Jsonb | None:
    """The cursor as the function's jsonb, or a 422 like any invalid query parameter."""
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        cursor = model.model_validate(json.loads(raw))
    except (binascii.Error, ValueError, ValidationError):
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("query", "cursor"), "msg": "Invalid cursor"}]
        ) from None
    return Jsonb(cursor.model_dump(mode="json"))


async def page(
    conn: AsyncConnection,
    topic_id: UUID,
    include_subtopics: bool,
    cursor: str | None,
    limit: int,
) -> NotePage:
    # One more than the page holds tells whether another page follows
    rows = await fetch_all(
        conn,
        NoteSummary,
        "SELECT * FROM app.study_notes_list(%s, %s, %s, %s)",
        topic_id,
        include_subtopics,
        decode_cursor(cursor, NoteCursor),
        limit + 1,
    )
    notes = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = notes[-1]
        next_cursor = encode_cursor(
            NoteCursor(note_date=last.note_date, created_at=last.created_at, id=last.id)
        )
    return NotePage(notes=notes, next_cursor=next_cursor)


async def trash_page(conn: AsyncConnection, cursor: str | None, limit: int) -> TrashPage:
    rows = await fetch_all(
        conn,
        TrashedNote,
        "SELECT * FROM app.study_notes_trash_list(%s, %s)",
        decode_cursor(cursor, TrashCursor),
        limit + 1,
    )
    notes = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = notes[-1]
        next_cursor = encode_cursor(TrashCursor(deleted_at=last.deleted_at, id=last.id))
    return TrashPage(notes=notes, next_cursor=next_cursor)


async def get(conn: AsyncConnection, note_id: UUID) -> NoteOut | None:
    return await fetch_optional(conn, NoteOut, "SELECT * FROM app.study_note_get(%s)", note_id)


async def create(conn: AsyncConnection, note: NoteCreate) -> NoteOut:
    # In the payload, id means "update this note": a create's id is new_id (spec 09)
    fields = note.model_dump(mode="json", exclude_none=True, exclude={"id"})
    if note.id is not None:
        fields["new_id"] = str(note.id)
    return await fetch_one(conn, NoteOut, "SELECT * FROM app.study_note_save(%s)", Jsonb(fields))


async def update(conn: AsyncConnection, note_id: UUID, note: NoteUpdate) -> NoteOut | None:
    payload = Jsonb({**note.model_dump(mode="json", exclude_none=True), "id": str(note_id)})
    return await fetch_optional(conn, NoteOut, "SELECT * FROM app.study_note_save(%s)", payload)


async def set_trashed(conn: AsyncConnection, note_id: UUID, trashed: bool) -> NoteOut | None:
    if trashed:
        query = "SELECT * FROM app.study_note_trash(%s)"
    else:
        query = "SELECT * FROM app.study_note_restore(%s)"
    return await fetch_optional(conn, NoteOut, query, note_id)


async def search(
    conn: AsyncConnection, q: str, topic_id: UUID | None, limit: int
) -> list[SearchHit]:
    return await fetch_all(
        conn, SearchHit, "SELECT * FROM app.study_search(%s, %s, %s)", q, topic_id, limit
    )
