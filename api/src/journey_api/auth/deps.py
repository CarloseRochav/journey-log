from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyCookie
from psycopg import AsyncConnection
from psycopg.pq import TransactionStatus

from journey_api.auth.service import User, act_as, session_user
from journey_api.db import PoolDep
from journey_api.request_log import set_log_user

COOKIE_NAME = "journey_session"

SessionToken = Annotated[str | None, Depends(APIKeyCookie(name=COOKIE_NAME, auto_error=False))]


async def current_user(request: Request, pool: PoolDep, token: SessionToken) -> User:
    user = await session_user(pool, token) if token else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not_authenticated")
    set_log_user(request, user.id)
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def get_conn(pool: PoolDep, user: CurrentUser) -> AsyncGenerator[AsyncConnection]:
    """One transaction as the current user. Use DbConn, which ends it before the response."""
    # transaction() forbids commit() inside, which would also end the settings
    async with pool.connection() as conn, conn.transaction():
        await act_as(conn, user)
        yield conn
        # Postgres answers COMMIT with a rollback here, and psycopg does not raise
        if conn.info.transaction_status == TransactionStatus.INERROR:
            raise RuntimeError("a database error was caught without a savepoint")


# With the default scope FastAPI would commit after the response is sent, and a failed
# commit would look like success
DbConn = Annotated[AsyncConnection, Depends(get_conn, scope="function")]
