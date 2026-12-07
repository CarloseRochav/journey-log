from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from journey_api.db import fetch_all, fetch_one, fetch_optional
from journey_api.study.schemas import TopicChanges, TopicIn, TopicNode, TopicOut


async def tree(conn: AsyncConnection, include_archived: bool) -> list[TopicNode]:
    return await fetch_all(
        conn, TopicNode, "SELECT * FROM app.study_topics_tree(%s)", include_archived
    )


async def create(conn: AsyncConnection, topic: TopicIn) -> TopicOut:
    payload = Jsonb(topic.model_dump(mode="json"))
    return await fetch_one(
        conn,
        TopicOut,
        "SELECT id, parent_id, title, status, position, archived_at IS NOT NULL AS archived,"
        " created_at FROM app.study_topic_create(%s)",
        payload,
    )


async def update(conn: AsyncConnection, topic_id: UUID, changes: TopicChanges) -> TopicOut | None:
    payload = Jsonb(changes.model_dump(mode="json", exclude_none=True))
    return await fetch_optional(
        conn,
        TopicOut,
        "SELECT id, parent_id, title, status, position, archived_at IS NOT NULL AS archived,"
        " created_at FROM app.study_topic_update(%s, %s)",
        topic_id,
        payload,
    )


async def move(
    conn: AsyncConnection, topic_id: UUID, parent_id: UUID | None, position: int | None
) -> TopicOut | None:
    return await fetch_optional(
        conn,
        TopicOut,
        "SELECT id, parent_id, title, status, position, archived_at IS NOT NULL AS archived,"
        " created_at FROM app.study_topic_move(%s, %s, %s)",
        topic_id,
        parent_id,
        position,
    )


async def archive(conn: AsyncConnection, topic_id: UUID, archived: bool) -> TopicOut | None:
    if archived:
        query = (
            "SELECT id, parent_id, title, status, position, archived_at IS NOT NULL AS archived,"
            " created_at FROM app.study_topic_archive(%s)"
        )
    else:
        query = (
            "SELECT id, parent_id, title, status, position, archived_at IS NOT NULL AS archived,"
            " created_at FROM app.study_topic_restore(%s)"
        )
    return await fetch_optional(conn, TopicOut, query, topic_id)


async def delete(conn: AsyncConnection, topic_id: UUID) -> bool:
    cursor = await conn.execute("SELECT app.study_topic_delete(%s)", (topic_id,))
    return await cursor.fetchone() == (True,)
