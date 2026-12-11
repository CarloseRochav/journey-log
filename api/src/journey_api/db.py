from typing import Annotated, LiteralString

from fastapi import Depends, Request
from psycopg import AsyncConnection
from psycopg.rows import class_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

type Pool = AsyncConnectionPool[AsyncConnection]

# How long a request waits for a connection before its 503. Long enough for one connect
# (CONNECT_TIMEOUT_SECONDS) while Neon wakes, and below the browser's 15 s, so the page gets
# the answer; psycopg's default of 30 s is above it.
POOL_TIMEOUT_SECONDS = 12

# Neon takes a few seconds to wake (spec 09): at 2 s the first request after a sleep failed
CONNECT_TIMEOUT_SECONDS = 10


def create_pool(database_url: str) -> Pool:
    """A closed pool that recovers within seconds once the database is back."""
    return AsyncConnectionPool(
        database_url,
        kwargs={
            "connect_timeout": CONNECT_TIMEOUT_SECONDS,
            # Poolers such as Neon's do not support prepared statements
            "prepare_threshold": None,
        },
        min_size=1,
        max_size=5,
        open=False,
        timeout=POOL_TIMEOUT_SECONDS,
        # Replaces connections that died while idle, e.g. in a database restart
        check=AsyncConnectionPool.check_connection,
        # The retry delay doubles until this limit. The default of 5 minutes would
        # keep the API degraded for up to two minutes after the database returns.
        reconnect_timeout=5,
    )


def get_pool(request: Request) -> Pool:
    return request.app.state.pool


PoolDep = Annotated[Pool, Depends(get_pool)]


async def fetch_all[Row: BaseModel](
    conn: AsyncConnection, model: type[Row], query: LiteralString, *args: object
) -> list[Row]:
    async with conn.cursor(row_factory=class_row(model)) as cursor:
        await cursor.execute(query, args)
        return await cursor.fetchall()


async def fetch_optional[Row: BaseModel](
    conn: AsyncConnection, model: type[Row], query: LiteralString, *args: object
) -> Row | None:
    rows = await fetch_all(conn, model, query, *args)
    return rows[0] if rows else None


async def fetch_one[Row: BaseModel](
    conn: AsyncConnection, model: type[Row], query: LiteralString, *args: object
) -> Row:
    """For functions that return a row or raise."""
    (row,) = await fetch_all(conn, model, query, *args)
    return row
