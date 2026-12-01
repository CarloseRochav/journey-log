from datetime import date
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from journey_api.db import fetch_all, fetch_one, fetch_optional
from journey_api.kpis.schemas import KpiChanges, KpiIn, KpiOut, KpiStatusOut


async def kpis(conn: AsyncConnection) -> list[KpiOut]:
    return await fetch_all(conn, KpiOut, "SELECT * FROM app.kpis_list()")


async def create(conn: AsyncConnection, kpi: KpiIn) -> KpiOut:
    payload = Jsonb(kpi.model_dump(mode="json"))
    return await fetch_one(conn, KpiOut, "SELECT * FROM app.kpi_create(%s)", payload)


async def update(conn: AsyncConnection, kpi_id: UUID, changes: KpiChanges) -> KpiOut | None:
    payload = Jsonb(changes.model_dump(mode="json", exclude_unset=True))
    return await fetch_optional(
        conn, KpiOut, "SELECT * FROM app.kpi_update(%s, %s)", kpi_id, payload
    )


async def delete(conn: AsyncConnection, kpi_id: UUID) -> bool:
    cursor = await conn.execute("SELECT app.kpi_delete(%s)", (kpi_id,))
    return await cursor.fetchone() == (True,)


async def status(conn: AsyncConnection, kpi_id: UUID, at: date | None) -> KpiStatusOut | None:
    return await fetch_optional(
        conn, KpiStatusOut, "SELECT * FROM app.kpi_status(%s, %s)", kpi_id, at
    )
