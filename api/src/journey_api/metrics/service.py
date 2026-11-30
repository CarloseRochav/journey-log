from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from journey_api.db import fetch_all, fetch_one, fetch_optional
from journey_api.metrics.schemas import MetricChanges, MetricIn, MetricOut


async def metrics(conn: AsyncConnection, include_archived: bool) -> list[MetricOut]:
    return await fetch_all(conn, MetricOut, "SELECT * FROM app.metrics_list(%s)", include_archived)


async def define(conn: AsyncConnection, metric: MetricIn) -> MetricOut:
    payload = Jsonb(metric.model_dump(mode="json"))
    return await fetch_one(conn, MetricOut, "SELECT * FROM app.metric_define(%s)", payload)


async def update(
    conn: AsyncConnection, metric_id: UUID, changes: MetricChanges
) -> MetricOut | None:
    payload = Jsonb(changes.model_dump(mode="json", exclude_unset=True))
    return await fetch_optional(
        conn, MetricOut, "SELECT * FROM app.metric_update(%s, %s)", metric_id, payload
    )


async def archive(conn: AsyncConnection, metric_id: UUID, archived: bool) -> MetricOut | None:
    return await fetch_optional(
        conn, MetricOut, "SELECT * FROM app.metric_archive(%s, %s)", metric_id, archived
    )
