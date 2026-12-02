"""The login rate limit: 5 failures within 15 minutes lock an email until 15 minutes after the 5th.

Time is moved by shifting what is stored, so the limits are those of the database's clock.
"""

import asyncio
import io
import re
import threading
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from httpx import AsyncClient, Response
from psycopg.errors import InsufficientPrivilege, NotNullViolation

from concurrency import wait_until_blocked
from conftest import (
    COOKIE,
    Tenant,
    Tenants,
    TestDatabase,
    as_cookie,
    create_user,
    new_session,
    new_token,
    running_app,
    session_user,
    sha256,
)
from database import (
    TEST_DATABASE,
    function_definitions,
    rebuild_database,
    upgrade,
    upgrade_to_head,
)
from journey_api import cli
from journey_api.auth import service
from journey_api.auth.passwords import hash_password

FUNCTIONS_AT_0009 = Path(__file__).with_name("functions_at_0009.sql")

PASSWORD = "Correct hörse battery"
INVALID = {"detail": "invalid_credentials"}
WINDOW = timedelta(minutes=15)
# For what must not wait; longer than any call takes
SOON = "-c lock_timeout=3s"


@pytest.fixture(scope="module")
def stored_hash() -> str:
    return hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def no_attempts_left(migrated_db: TestDatabase) -> Iterator[None]:
    # Connects anew each time: the upgrade test rebuilds the database
    def clear() -> None:
        with psycopg.connect(migrated_db.superuser_url, dbname=TEST_DATABASE) as conn:
            conn.execute("DELETE FROM app.login_attempts")

    clear()
    yield
    clear()


@pytest.fixture
def user(owner: psycopg.Connection, stored_hash: str) -> Iterator[Tenant]:
    user = create_user(owner, f"limit-{uuid4()}@example.com", stored_hash)
    yield user
    owner.execute("DELETE FROM app.users WHERE id = %s", (user.id,))


@pytest.fixture
def verified(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The hashes that passwords were verified against."""
    hashes: list[str] = []
    verify = service.verify_password

    def spy(password: str, password_hash: str) -> bool:
        hashes.append(password_hash)
        return verify(password, password_hash)

    monkeypatch.setattr(service, "verify_password", spy)
    return hashes


def new_email() -> str:
    return f"nobody-{uuid4()}@example.com"


async def log_in(client: AsyncClient, email: str, password: str = PASSWORD) -> Response:
    # The same request ID each time, so that responses can be compared header by header
    return await client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-Request-ID": "0" * 32},
    )


async def fail(client: AsyncClient, email: str, times: int) -> None:
    for _ in range(times):
        response = await log_in(client, email, "not the password")
        assert (response.status_code, response.json()) == (401, INVALID)


def start(conn: psycopg.Connection, email: str) -> bool:
    row = conn.execute("SELECT app.login_attempt_start(%s)", (email,)).fetchone()
    assert row is not None
    return row[0]


def lock(conn: psycopg.Connection, email: str) -> None:
    assert [start(conn, email) for _ in range(6)] == [True] * 5 + [False]


def age(superuser: psycopg.Connection, email: str, by: timedelta) -> None:
    """Make the failures of an email look as if they happened that much earlier."""
    cursor = superuser.execute(
        "UPDATE app.login_attempts SET expires_at = expires_at - %(by)s,"
        " failed_at = ARRAY(SELECT t - %(by)s FROM unnest(failed_at) t ORDER BY t)"
        " WHERE email_hash = %(hash)s",
        {"by": by, "hash": sha256(email)},
    )
    assert cursor.rowcount == 1


def stored(superuser: psycopg.Connection, email: str) -> tuple[list[datetime], datetime] | None:
    row = superuser.execute(
        "SELECT failed_at, expires_at FROM app.login_attempts WHERE email_hash = %s",
        (sha256(email),),
    ).fetchone()
    return None if row is None else (row[0], row[1])


def failures(superuser: psycopg.Connection, email: str) -> int:
    row = stored(superuser, email)
    return 0 if row is None else len(row[0])


# --- The limit and its window ---


async def test_right_password_is_refused_after_5_failures(
    client: AsyncClient, superuser: psycopg.Connection, user: Tenant
) -> None:
    await fail(client, user.email, 5)

    refused = await log_in(client, user.email)
    assert (refused.status_code, refused.json()) == (401, INVALID)

    age(superuser, user.email, WINDOW - timedelta(seconds=30))
    assert (await log_in(client, user.email)).status_code == 401

    age(superuser, user.email, timedelta(seconds=30))
    assert (await log_in(client, user.email)).status_code == 200


async def test_right_password_is_accepted_after_4_failures(
    client: AsyncClient, user: Tenant
) -> None:
    await fail(client, user.email, 4)

    assert (await log_in(client, user.email)).status_code == 200


def test_refused_attempts_do_not_extend_the_lock(
    api: psycopg.Connection, superuser: psycopg.Connection
) -> None:
    email = new_email()
    lock(api, email)
    age(superuser, email, timedelta(minutes=10))
    before = stored(superuser, email)

    assert start(api, email) is False

    assert stored(superuser, email) == before
    age(superuser, email, timedelta(minutes=5))
    assert start(api, email) is True
    assert failures(superuser, email) == 1


def test_old_failures_do_not_count(api: psycopg.Connection, superuser: psycopg.Connection) -> None:
    email = new_email()
    assert [start(api, email) for _ in range(4)] == [True] * 4
    age(superuser, email, WINDOW - timedelta(minutes=1))
    # All 4 leave the window, though the row has not expired
    superuser.execute(
        "UPDATE app.login_attempts SET failed_at ="
        " ARRAY(SELECT t - interval '1 minute' FROM unnest(failed_at) t ORDER BY t)"
        " WHERE email_hash = %s",
        (sha256(email),),
    )

    assert start(api, email) is True
    assert failures(superuser, email) == 1


def test_the_lock_lasts_from_the_fifth_failure(
    api: psycopg.Connection, superuser: psycopg.Connection
) -> None:
    email = new_email()
    for _ in range(4):
        assert start(api, email) is True
        age(superuser, email, timedelta(minutes=3))
    # 12, 9, 6 and 3 minutes ago
    assert start(api, email) is True

    # The first failure is older than the window by now, but the fifth is not
    age(superuser, email, timedelta(minutes=14))
    assert start(api, email) is False

    age(superuser, email, timedelta(minutes=1))
    assert start(api, email) is True


def test_the_window_slides(api: psycopg.Connection, superuser: psycopg.Connection) -> None:
    email = new_email()
    for _ in range(4):
        assert start(api, email) is True
        age(superuser, email, timedelta(minutes=4))
    # 16, 12, 8 and 4 minutes ago: the first has left the window
    assert start(api, email) is True
    assert failures(superuser, email) == 4

    assert start(api, email) is True
    assert start(api, email) is False


def test_what_is_stored(api: psycopg.Connection, superuser: psycopg.Connection) -> None:
    email = new_email()
    for _ in range(3):
        start(api, email)

    row = stored(superuser, email)
    assert row is not None
    failed_at, expires_at = row
    assert failed_at == sorted(failed_at)
    assert abs(failed_at[-1] - datetime.now(UTC)) < timedelta(minutes=1)
    assert expires_at == failed_at[-1] + WINDOW


def test_an_older_attempt_that_is_counted_later(
    api: psycopg.Connection, migrated_db: TestDatabase, superuser: psycopg.Connection
) -> None:
    """now() is the start of a transaction, which is not the order of the counts."""
    email = new_email()
    with psycopg.connect(migrated_db.api_url) as older:
        older.execute("SELECT now()")
        assert [start(api, email) for _ in range(4)] == [True] * 4
        assert start(older, email) is True

    row = stored(superuser, email)
    assert row is not None
    failed_at, expires_at = row
    assert failed_at == sorted(failed_at)
    assert expires_at == failed_at[-1] + WINDOW
    assert start(api, email) is False


# --- What clears the failures ---


async def test_login_clears_the_failures(
    client: AsyncClient, superuser: psycopg.Connection, user: Tenant
) -> None:
    await fail(client, user.email, 4)
    assert failures(superuser, user.email) == 4

    assert (await log_in(client, user.email)).status_code == 200

    assert stored(superuser, user.email) is None
    await fail(client, user.email, 4)
    assert (await log_in(client, user.email)).status_code == 200


async def test_set_password_clears_the_failures(
    client: AsyncClient,
    superuser: psycopg.Connection,
    migrated_db: TestDatabase,
    monkeypatch: pytest.MonkeyPatch,
    user: Tenant,
) -> None:
    await fail(client, user.email, 5)
    assert (await log_in(client, user.email)).status_code == 401

    monkeypatch.setenv("JOURNEY_MIGRATION_DATABASE_URL", migrated_db.owner_url)
    new = "another good password"
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(new.encode()), encoding="utf-8"))
    assert cli.main(["set-password", user.email.upper()]) == 0

    assert stored(superuser, user.email) is None
    assert (await log_in(client, user.email, new)).status_code == 200


def test_set_password_clears_only_that_email(
    owner: psycopg.Connection,
    api: psycopg.Connection,
    superuser: psycopg.Connection,
    tenants: Tenants,
) -> None:
    lock(api, tenants.a.email)
    lock(api, tenants.b.email)

    owner.execute("SELECT app.user_set_password(%s, 'new hash')", (tenants.a.email.upper(),))

    assert stored(superuser, tenants.a.email) is None
    assert failures(superuser, tenants.b.email) == 5


def test_a_login_clears_no_other_failures(
    api: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    unknown = new_email()
    for email in (tenants.a.email, tenants.b.email, unknown):
        lock(api, email)

    new_session(tenants, tenants.a)

    assert stored(superuser, tenants.a.email) is None
    assert failures(superuser, tenants.b.email) == 5
    assert failures(superuser, unknown) == 5


def test_without_a_user_nothing_is_cleared(
    api: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    lock(api, tenants.a.email)

    with pytest.raises(NotNullViolation):
        api.execute("SELECT app.session_create(%s)", (bytes(32),))

    assert failures(superuser, tenants.a.email) == 5


async def test_open_session_works_during_a_lock(
    client: AsyncClient, api: psycopg.Connection, tenants: Tenants
) -> None:
    headers = as_cookie(new_token(tenants, tenants.a))
    lock(api, tenants.a.email)

    response = await client.get("/api/auth/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["email"] == tenants.a.email


# --- Which email it is ---


async def test_unknown_email_is_locked_the_same_way(
    client: AsyncClient, api: psycopg.Connection, superuser: psycopg.Connection
) -> None:
    email = new_email()
    await fail(client, email, 5)

    assert start(api, email) is False
    await fail(client, email, 1)
    assert failures(superuser, email) == 5


async def test_case_and_spaces_give_no_more_attempts(
    client: AsyncClient, superuser: psycopg.Connection, user: Tenant
) -> None:
    email = user.email
    variants = [email.upper(), f" {email}", f"{email}  ", f"  {email.title()} ", email]
    for variant in variants:
        await fail(client, variant, 1)

    assert failures(superuser, email) == 5
    assert (await log_in(client, email)).status_code == 401


def test_only_a_hash_of_the_email_is_stored(
    api: psycopg.Connection, superuser: psycopg.Connection
) -> None:
    email = new_email()
    start(api, f" {email.upper()} ")

    rows = superuser.execute("SELECT email_hash, t::text FROM app.login_attempts t").fetchall()
    assert [row[0] for row in rows] == [sha256(email)]
    assert "@" not in rows[0][1]
    assert email.encode().hex() not in rows[0][1]


# --- One answer ---


async def test_wrong_unknown_and_locked_look_the_same(
    client: AsyncClient,
    api: psycopg.Connection,
    user: Tenant,
    tenants: Tenants,
    verified: list[str],
) -> None:
    lock(api, tenants.a.email)
    locked_unknown = new_email()
    lock(api, locked_unknown)

    responses = [
        await log_in(client, user.email, "not the password"),
        await log_in(client, new_email()),
        await log_in(client, tenants.a.email),
        await log_in(client, locked_unknown),
    ]

    for response in responses:
        assert response.status_code == 401
        assert response.content == responses[0].content
        assert response.headers.raw == responses[0].headers.raw
        assert COOKIE not in response.headers.get("set-cookie", "")
    assert responses[0].json() == INVALID
    # One verification each, with the same parameters
    parameters = [re.sub(r"\$[^$]+\$[^$]+$", "", password_hash) for password_hash in verified]
    assert parameters == [parameters[0]] * 4


async def test_locked_email_logs_nobody_in_whatever_the_verification_says(
    client: AsyncClient,
    owner: psycopg.Connection,
    api: psycopg.Connection,
    user: Tenant,
    stored_hash: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hashes: list[str] = []

    def accept(password: str, password_hash: str) -> bool:
        hashes.append(password_hash)
        return True

    monkeypatch.setattr(service, "verify_password", accept)
    lock(api, user.email)

    assert (await log_in(client, user.email)).status_code == 401

    assert len(hashes) == 1
    assert hashes[0] != stored_hash
    sessions = owner.execute("SELECT 1 FROM app.sessions WHERE user_id = %s", (user.id,)).fetchall()
    assert sessions == []


# --- Attempts at the same time ---


async def test_of_20_attempts_at_once_5_are_verified(
    client: AsyncClient,
    superuser: psycopg.Connection,
    user: Tenant,
    stored_hash: str,
    verified: list[str],
) -> None:
    responses = await asyncio.gather(
        *(log_in(client, user.email, f"not the password {i}") for i in range(20))
    )

    assert {response.status_code for response in responses} == {401}
    assert len(verified) == 20
    assert verified.count(stored_hash) == 5
    assert failures(superuser, user.email) == 5


async def test_an_attempt_that_crashes_stays_counted(
    client: AsyncClient,
    superuser: psycopg.Connection,
    user: Tenant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def crash(password: str, password_hash: str) -> bool:
        raise RuntimeError

    monkeypatch.setattr(service, "verify_password", crash)

    assert (await log_in(client, user.email)).status_code == 500
    assert failures(superuser, user.email) == 1


# --- Pruning ---


def expired(api: psycopg.Connection, superuser: psycopg.Connection, count: int) -> list[str]:
    emails = [new_email() for _ in range(count)]
    for email in emails:
        start(api, email)
    for email in emails:
        age(superuser, email, WINDOW)
    return emails


def test_expired_rows_are_pruned(api: psycopg.Connection, superuser: psycopg.Connection) -> None:
    old = expired(api, superuser, 3)
    live, locked, new = new_email(), new_email(), new_email()
    start(superuser, live)
    lock(superuser, locked)

    start(api, new)

    assert [stored(superuser, email) for email in old] == [None] * 3
    assert [failures(superuser, email) for email in (live, locked, new)] == [1, 5, 1]


def test_a_refused_attempt_prunes_too(
    api: psycopg.Connection, superuser: psycopg.Connection
) -> None:
    email = new_email()
    lock(api, email)
    (old,) = expired(api, superuser, 1)

    assert start(api, email) is False
    assert stored(superuser, old) is None


def test_pruning_does_not_wait_for_a_locked_row(
    api: psycopg.Connection, migrated_db: TestDatabase, superuser: psycopg.Connection
) -> None:
    held, free = expired(api, superuser, 2)

    with (
        psycopg.connect(migrated_db.api_url, options=SOON, autocommit=True) as other,
        superuser.transaction(),
    ):
        hold(superuser, [held])
        assert start(other, new_email()) is True

    assert stored(superuser, held) is not None
    assert stored(superuser, free) is None


def hold(superuser: psycopg.Connection, emails: Sequence[str]) -> None:
    superuser.execute(
        "SELECT 1 FROM app.login_attempts WHERE email_hash = ANY(%s) FOR UPDATE",
        ([sha256(email) for email in emails],),
    )


def test_a_waiting_login_holds_no_row_of_another(
    api: psycopg.Connection, migrated_db: TestDatabase, superuser: psycopg.Connection
) -> None:
    """Pruning before counting would: each of two logins could then wait for the other."""
    first, second = expired(api, superuser, 2)

    with (
        ThreadPoolExecutor() as pool,
        psycopg.connect(migrated_db.superuser_url, dbname=TEST_DATABASE) as holder,
        psycopg.connect(migrated_db.api_url, autocommit=True) as one,
        psycopg.connect(migrated_db.api_url, options=SOON, autocommit=True) as two,
    ):
        hold(holder, [first])
        waiting = pool.submit(start, one, first)
        try:
            wait_until_blocked(superuser, one)
            assert start(two, second) is True
        finally:
            holder.rollback()
        assert waiting.result(timeout=30) is True

    assert [failures(superuser, email) for email in (first, second)] == [1, 1]


def test_concurrent_logins_of_expired_emails_do_not_deadlock(
    api: psycopg.Connection, migrated_db: TestDatabase, superuser: psycopg.Connection
) -> None:
    size = 6
    for _ in range(15):
        emails = expired(api, superuser, size)
        barrier = threading.Barrier(size, timeout=30)

        def attempt(email: str, barrier: threading.Barrier = barrier) -> bool:
            with psycopg.connect(migrated_db.api_url) as conn:
                barrier.wait()
                return start(conn, email)

        with ThreadPoolExecutor(size) as pool:
            assert list(pool.map(attempt, emails, timeout=60)) == [True] * size
        assert [failures(superuser, email) for email in emails] == [1] * size


# --- Access ---


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM app.login_attempts",
        "INSERT INTO app.login_attempts VALUES (''::bytea, '{}', now())",
        "UPDATE app.login_attempts SET expires_at = now()",
        "DELETE FROM app.login_attempts",
    ],
)
def test_api_has_no_access_to_the_table(api: psycopg.Connection, statement: str) -> None:
    with pytest.raises(InsufficientPrivilege, match="permission denied for table"):
        api.execute(statement.encode())


# --- 0009 -> 0010 in-place upgrade ---


@pytest.fixture
def database_at_0009(migrated_db: TestDatabase) -> Iterator[TestDatabase]:
    """Rebuilt from zero up to 0009, with its functions. Restores head after the test."""
    rebuild_database(migrated_db.superuser_url)
    upgrade(migrated_db.owner_url, "0009")
    with psycopg.connect(migrated_db.owner_url) as owner:
        # The files that 0003 applies are those of 0010 by now
        owner.execute(FUNCTIONS_AT_0009.read_bytes())
    yield migrated_db
    rebuild_database(migrated_db.superuser_url)
    upgrade_to_head(migrated_db.owner_url)


async def test_upgrade_from_0009_keeps_users_and_sessions(
    stored_hash: str, monkeypatch: pytest.MonkeyPatch, database_at_0009: TestDatabase
) -> None:
    db = database_at_0009
    for function in function_definitions(db.owner_url):
        assert "login_attempts" not in function["definition"], function["name"]
    with psycopg.connect(db.owner_url, autocommit=True) as owner:
        user = create_user(owner, "existing@example.com", stored_hash)
    tenants = Tenants(user, Tenant(id=uuid4(), email=""), api_url=db.api_url)
    session = new_session(tenants, user)

    upgrade_to_head(db.owner_url)

    with psycopg.connect(db.api_url, autocommit=True) as conn:
        assert session_user(conn, session) == (user.id, user.email, "Etc/UTC")
    monkeypatch.setenv("JOURNEY_DATABASE_URL", db.api_url)
    async with running_app() as client:
        assert (await log_in(client, user.email)).status_code == 200
        await fail(client, user.email, 5)
        assert (await log_in(client, user.email)).status_code == 401

    # The same definitions and grants as a database built from zero
    upgraded = function_definitions(db.owner_url)
    rebuild_database(db.superuser_url)
    upgrade_to_head(db.owner_url)
    assert upgraded == function_definitions(db.owner_url)
