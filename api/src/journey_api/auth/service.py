import asyncio
import hashlib
import logging
import secrets
from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import class_row

from journey_api.auth.passwords import hash_password, verify_password
from journey_api.db import Pool

# For unknown and locked emails, so that they take as long as a wrong password
_DUMMY_HASH = hash_password(secrets.token_urlsafe(32))

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class User:
    id: UUID
    email: str
    timezone: str


@dataclass(frozen=True)
class _StoredUser(User):
    password_hash: str


async def log_in(pool: Pool, email: str, password: str) -> tuple[User, str] | None:
    """The user and the token of a new session, or None."""
    # Commits the attempt as a failure before its password is verified
    async with pool.connection() as conn:
        cursor = await conn.execute("SELECT app.login_attempt_start(%s)", (email,))
        allowed = await cursor.fetchone() == (True,)
        async with conn.cursor(row_factory=class_row(_StoredUser)) as users:
            await users.execute("SELECT * FROM app.user_get_by_email(%s)", (email,))
            stored = await users.fetchone()
    if not allowed:
        # Without the email or its hash: either names the person
        logger.info("login_locked", extra={"event": "login_locked"})
        stored = None

    # In a thread, and without a connection: this takes long, by design
    password_hash = _DUMMY_HASH if stored is None else stored.password_hash
    valid = await asyncio.to_thread(verify_password, password, password_hash)
    if stored is None or not valid:
        return None

    user = User(id=stored.id, email=stored.email, timezone=stored.timezone)
    token = secrets.token_urlsafe(32)
    # Commits here, before the cookie is sent. Also clears the failures of the email
    async with pool.connection() as conn:
        await act_as(conn, user)
        await conn.execute("SELECT app.session_create(%s)", (_hash_token(token),))
    return user, token


async def session_user(pool: Pool, token: str) -> User | None:
    """The user of an unexpired session. Its connection is back in the pool afterwards."""
    async with pool.connection() as conn, conn.cursor(row_factory=class_row(User)) as cursor:
        await cursor.execute("SELECT * FROM app.session_get(%s)", (_hash_token(token),))
        return await cursor.fetchone()


async def log_out(conn: AsyncConnection, token: str) -> None:
    await conn.execute("SELECT app.session_delete(%s)", (_hash_token(token),))


async def act_as(conn: AsyncConnection, user: User) -> None:
    """Set the tenant and the time zone, for this transaction only."""
    await conn.execute(
        "SELECT set_config('app.user_id', %s, true), set_config('TimeZone', %s, true)",
        (str(user.id), user.timezone),
    )


def _hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()
