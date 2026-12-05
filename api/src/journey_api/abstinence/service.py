from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from journey_api.abstinence.schemas import (
    LapseChanges,
    LapseIn,
    LapseOut,
    RunOut,
    StatusOut,
    TrackerChanges,
    TrackerIn,
    TrackerOut,
)
from journey_api.db import fetch_all, fetch_one, fetch_optional


async def trackers(conn: AsyncConnection) -> list[TrackerOut]:
    return await fetch_all(conn, TrackerOut, "SELECT * FROM app.trackers_list()")


async def create_tracker(conn: AsyncConnection, tracker: TrackerIn) -> TrackerOut:
    payload = Jsonb(tracker.model_dump(mode="json"))
    return await fetch_one(conn, TrackerOut, "SELECT * FROM app.tracker_create(%s)", payload)


async def update_tracker(
    conn: AsyncConnection, tracker_id: UUID, changes: TrackerChanges
) -> TrackerOut | None:
    # An absent craving_metric_id is not null, which clears it
    payload = Jsonb(changes.model_dump(mode="json", exclude_unset=True))
    return await fetch_optional(
        conn, TrackerOut, "SELECT * FROM app.tracker_update(%s, %s)", tracker_id, payload
    )


async def status(conn: AsyncConnection, tracker_id: UUID) -> StatusOut | None:
    return await fetch_optional(
        conn, StatusOut, "SELECT * FROM app.abstinence_status(%s)", tracker_id
    )


async def lapses(conn: AsyncConnection, tracker_id: UUID, voided: bool) -> list[LapseOut] | None:
    # The list is empty for an unknown tracker too
    if await status(conn, tracker_id) is None:
        return None
    return await fetch_all(
        conn, LapseOut, "SELECT * FROM app.lapses_list(%s, %s)", tracker_id, voided
    )


async def runs(conn: AsyncConnection, tracker_id: UUID) -> list[RunOut] | None:
    # The list is empty for an unknown tracker too
    if await status(conn, tracker_id) is None:
        return None
    return await fetch_all(conn, RunOut, "SELECT * FROM app.abstinence_runs(%s)", tracker_id)


async def create_lapse(conn: AsyncConnection, tracker_id: UUID, lapse: LapseIn) -> LapseOut | None:
    payload = Jsonb(lapse.model_dump(mode="json"))
    return await fetch_optional(
        conn, LapseOut, "SELECT * FROM app.lapse_create(%s, %s)", tracker_id, payload
    )


async def update_lapse(
    conn: AsyncConnection, lapse_id: UUID, changes: LapseChanges
) -> LapseOut | None:
    # An absent lapse_time is not null, which clears it
    payload = Jsonb(changes.model_dump(mode="json", exclude_unset=True))
    return await fetch_optional(
        conn, LapseOut, "SELECT * FROM app.lapse_update(%s, %s)", lapse_id, payload
    )


async def void(conn: AsyncConnection, lapse_id: UUID, reason: str | None) -> LapseOut | None:
    return await fetch_optional(
        conn, LapseOut, "SELECT * FROM app.lapse_void(%s, %s)", lapse_id, reason
    )


async def unvoid(conn: AsyncConnection, lapse_id: UUID) -> LapseOut | None:
    return await fetch_optional(conn, LapseOut, "SELECT * FROM app.lapse_unvoid(%s)", lapse_id)


async def undo(conn: AsyncConnection, lapse_id: UUID) -> bool:
    cursor = await conn.execute("SELECT app.lapse_undo(%s)", (lapse_id,))
    return await cursor.fetchone() == (True,)
