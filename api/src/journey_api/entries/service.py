from datetime import date
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from journey_api.db import fetch_all, fetch_one, fetch_optional
from journey_api.entries.schemas import (
    EntryCreate,
    EntryIn,
    EntryOut,
    EntryPage,
    EntrySummary,
    LogIn,
)


async def page(
    conn: AsyncConnection,
    start: date | None,
    end: date | None,
    tag: str | None,
    cursor: date | None,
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
        cursor,
        limit + 1,
    )
    items = entries[:limit]
    next_cursor = items[-1].entry_date if len(entries) > limit else None
    return EntryPage(items=items, next_cursor=next_cursor)


async def get(conn: AsyncConnection, entry_id: UUID) -> EntryOut | None:
    return await fetch_optional(conn, EntryOut, "SELECT * FROM app.entry_get(%s)", entry_id)


async def create(conn: AsyncConnection, entry: EntryCreate) -> EntryOut:
    # Values too: a replay of the id must not set them again (spec 09)
    payload = Jsonb(entry.model_dump(mode="json"))
    return await fetch_one(conn, EntryOut, "SELECT * FROM app.entry_create(%s)", payload)


async def update(conn: AsyncConnection, entry_id: UUID, entry: EntryIn) -> EntryOut | None:
    updated = await fetch_optional(
        conn,
        EntryOut,
        "SELECT * FROM app.entry_update(%s, %s)",
        entry_id,
        _without_values(entry),
    )
    return None if updated is None else await _set_values(conn, updated, entry)


async def delete(conn: AsyncConnection, entry_id: UUID) -> bool:
    cursor = await conn.execute("SELECT app.entry_delete(%s)", (entry_id,))
    return await cursor.fetchone() == (True,)


async def log(conn: AsyncConnection, body: LogIn) -> EntryOut:
    payload = Jsonb(body.model_dump(mode="json"))
    return await fetch_one(conn, EntryOut, "SELECT * FROM app.entry_log(%s)", payload)


async def tags(conn: AsyncConnection) -> list[str]:
    cursor = await conn.execute("SELECT name FROM app.tags_list()")
    return [name for (name,) in await cursor.fetchall()]


def _without_values(entry: EntryIn) -> Jsonb:
    return Jsonb(entry.model_dump(mode="json", exclude={"metrics"}))


async def _set_values(conn: AsyncConnection, saved: EntryOut, entry: EntryIn) -> EntryOut:
    if not entry.metrics:
        return saved
    payload = Jsonb(entry.model_dump(mode="json")["metrics"])
    return await fetch_one(
        conn, EntryOut, "SELECT * FROM app.entry_metrics_set(%s, %s)", saved.id, payload
    )
