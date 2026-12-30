from datetime import date
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from journey_api.cursors import decode_cursor, encode_cursor
from journey_api.db import fetch_all, fetch_one, fetch_optional
from journey_api.entries.schemas import (
    EntryCreate,
    EntryCursor,
    EntryIn,
    EntryOut,
    EntryPage,
    EntrySummary,
    LogIn,
    RevisionOut,
)


async def page(
    conn: AsyncConnection,
    start: date | None,
    end: date | None,
    tag: str | None,
    cursor: str | None,
    limit: int,
) -> EntryPage:
    # One more than the page holds tells whether another page follows
    entries = await fetch_all(
        conn,
        EntrySummary,
        "SELECT * FROM app.entries_list(%s, %s, %s, %s, %s)",
        start,
        end,
        tag,
        decode_cursor(cursor, EntryCursor),
        limit + 1,
    )
    items = entries[:limit]
    next_cursor = None
    if len(entries) > limit:
        last = items[-1]
        next_cursor = encode_cursor(
            EntryCursor(entry_date=last.entry_date, entry_time=last.entry_time, id=last.id)
        )
    return EntryPage(items=items, next_cursor=next_cursor)


async def get(conn: AsyncConnection, entry_id: UUID) -> EntryOut | None:
    return await fetch_optional(conn, EntryOut, "SELECT * FROM app.entry_get(%s)", entry_id)


async def revisions(conn: AsyncConnection, entry_id: UUID) -> list[RevisionOut] | None:
    # The list is empty for an unknown entry too
    if await get(conn, entry_id) is None:
        return None
    return await fetch_all(
        conn, RevisionOut, "SELECT * FROM app.entry_revisions_list(%s)", entry_id
    )


async def create(conn: AsyncConnection, entry: EntryCreate) -> EntryOut:
    # Values too: a replay of the id must not set them again (spec 09)
    payload = Jsonb(entry.model_dump(mode="json"))
    return await fetch_one(conn, EntryOut, "SELECT * FROM app.entry_create(%s)", payload)


async def update(conn: AsyncConnection, entry_id: UUID, entry: EntryIn) -> EntryOut | None:
    # Values too: a call of their own would go around the check of the date (spec 13)
    changes = entry.model_dump(mode="json")
    if "entry_time" not in entry.model_fields_set:
        # Not null, which clears it: a client from before entry_time keeps the stored one
        del changes["entry_time"]
    return await fetch_optional(
        conn, EntryOut, "SELECT * FROM app.entry_update(%s, %s)", entry_id, Jsonb(changes)
    )


async def delete(conn: AsyncConnection, entry_id: UUID) -> bool:
    cursor = await conn.execute("SELECT app.entry_delete(%s)", (entry_id,))
    return await cursor.fetchone() == (True,)


async def log(conn: AsyncConnection, body: LogIn) -> EntryOut:
    payload = Jsonb(body.model_dump(mode="json"))
    return await fetch_one(conn, EntryOut, "SELECT * FROM app.entry_log(%s)", payload)


async def log_entry(conn: AsyncConnection, day: date) -> EntryOut | None:
    return await fetch_optional(conn, EntryOut, "SELECT * FROM app.entry_log_get(%s)", day)


async def tags(conn: AsyncConnection) -> list[str]:
    cursor = await conn.execute("SELECT name FROM app.tags_list()")
    return [name for (name,) in await cursor.fetchall()]
