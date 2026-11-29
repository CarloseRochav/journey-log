from typing import Annotated

from fastapi import Depends, Request
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

type Pool = AsyncConnectionPool[AsyncConnection]


def create_pool(database_url: str) -> Pool:
    """A closed pool that recovers within seconds once the database is back."""
    return AsyncConnectionPool(
        database_url,
        kwargs={
            "connect_timeout": 2,
            # Poolers such as Neon's do not support prepared statements
            "prepare_threshold": None,
        },
        min_size=1,
        max_size=5,
        open=False,
        # Replaces connections that died while idle, e.g. in a database restart
        check=AsyncConnectionPool.check_connection,
        # The retry delay doubles until this limit. The default of 5 minutes would
        # keep the API degraded for up to two minutes after the database returns.
        reconnect_timeout=5,
    )


def get_pool(request: Request) -> Pool:
    return request.app.state.pool


PoolDep = Annotated[Pool, Depends(get_pool)]
