"""The login limit per client IP: 20 failures within 15 minutes lock an IP (spec 06, slice 04).

The IP is X-Client-IP, which nginx sets. Time is moved by shifting what is stored, so the
limits are those of the database's clock.
"""

import asyncio
import base64
import ipaddress
import re
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from httpx import AsyncClient, Response
from psycopg.errors import CheckViolation, InsufficientPrivilege

from concurrency import wait_until_blocked
from conftest import (
    COOKIE,
    TEST_LOGIN_IP_KEY,
    Logs,
    Tenant,
    Tenants,
    TestDatabase,
    create_user,
    new_session,
    running_app,
    sha256,
)
from database import TEST_DATABASE
from journey_api.auth import service
from journey_api.auth.client_ip import INVALID_BUCKET, client_ip_bucket, client_ip_hash
from journey_api.auth.passwords import hash_password

PASSWORD = "Correct hörse battery"
INVALID = {"detail": "invalid_credentials"}
WINDOW = timedelta(minutes=15)
LIMIT = 20
# For what must not wait; longer than any call takes
SOON = "-c lock_timeout=3s"

IP = "203.0.113.7"
OTHER_IP = "198.51.100.23"
LOCKED_EVENT_FIELDS = {"time", "level", "logger", "message", "request_id", "event"}


@pytest.fixture(scope="module")
def stored_hash() -> str:
    return hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def no_attempts_left(migrated_db: TestDatabase) -> Iterator[None]:
    def clear() -> None:
        with psycopg.connect(migrated_db.superuser_url, dbname=TEST_DATABASE) as conn:
            conn.execute("DELETE FROM app.login_ip_attempts")
            conn.execute("DELETE FROM app.login_attempts")

    clear()
    yield
    clear()


@pytest.fixture
def user(owner: psycopg.Connection, stored_hash: str) -> Iterator[Tenant]:
    user = create_user(owner, f"ip-limit-{uuid4()}@example.com", stored_hash)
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


@pytest.fixture
async def strict(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    """The app as in production: a login without X-Client-IP is refused."""
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)
    monkeypatch.delenv("JOURNEY_COOKIE_SECURE", raising=False)
    monkeypatch.setenv("JOURNEY_REQUIRE_CLIENT_IP", "true")
    async with running_app() as client:
        yield client


def new_email() -> str:
    return f"nobody-{uuid4()}@example.com"


def ip_hash(address: str) -> bytes:
    """The key of an address's row: the HMAC of its bucket with the test key."""
    bucket = client_ip_bucket(address)
    assert bucket is not None
    return client_ip_hash(bucket, TEST_LOGIN_IP_KEY.encode())


async def log_in(
    client: AsyncClient,
    email: str,
    password: str = PASSWORD,
    ip: str | None = IP,
    headers: dict[str, str] | None = None,
) -> Response:
    # The same request ID each time, so that responses can be compared header by header
    sent = {"X-Request-ID": "0" * 32, **(headers or {})}
    if ip is not None:
        sent["X-Client-IP"] = ip
    return await client.post(
        "/api/auth/login", json={"email": email, "password": password}, headers=sent
    )


async def fail(client: AsyncClient, times: int, ip: str = IP) -> None:
    """Wrong passwords for as many emails, so that no email is locked."""
    for _ in range(times):
        response = await log_in(client, new_email(), "not the password", ip)
        assert (response.status_code, response.json()) == (401, INVALID)


def start(conn: psycopg.Connection, key: bytes) -> bool:
    row = conn.execute("SELECT app.login_ip_attempt_start(%s)", (key,)).fetchone()
    assert row is not None
    return row[0]


def lock(conn: psycopg.Connection, key: bytes) -> None:
    assert [start(conn, key) for _ in range(LIMIT + 1)] == [True] * LIMIT + [False]


def age(superuser: psycopg.Connection, key: bytes, by: timedelta) -> None:
    """Make the failures of an IP look as if they happened that much earlier."""
    cursor = superuser.execute(
        "UPDATE app.login_ip_attempts SET expires_at = expires_at - %(by)s,"
        " failed_at = ARRAY(SELECT t - %(by)s FROM unnest(failed_at) t ORDER BY t)"
        " WHERE ip_hash = %(hash)s",
        {"by": by, "hash": key},
    )
    assert cursor.rowcount == 1


def stored(superuser: psycopg.Connection, key: bytes) -> tuple[list[datetime], datetime] | None:
    row = superuser.execute(
        "SELECT failed_at, expires_at FROM app.login_ip_attempts WHERE ip_hash = %s", (key,)
    ).fetchone()
    return None if row is None else (row[0], row[1])


def failures(superuser: psycopg.Connection, key: bytes) -> int:
    row = stored(superuser, key)
    return 0 if row is None else len(row[0])


def ip_rows(superuser: psycopg.Connection) -> int:
    row = superuser.execute("SELECT count(*) FROM app.login_ip_attempts").fetchone()
    assert row is not None
    return row[0]


def email_failures(superuser: psycopg.Connection, email: str) -> int:
    row = superuser.execute(
        "SELECT cardinality(failed_at) FROM app.login_attempts WHERE email_hash = %s",
        (sha256(email),),
    ).fetchone()
    return 0 if row is None else row[0]


def email_rows(superuser: psycopg.Connection) -> int:
    row = superuser.execute("SELECT count(*) FROM app.login_attempts").fetchone()
    assert row is not None
    return row[0]


def random_key() -> bytes:
    return sha256(str(uuid4()))


# --- The limit and its window ---


async def test_the_21st_failure_from_one_ip_is_refused_whatever_the_email(
    client: AsyncClient, superuser: psycopg.Connection, user: Tenant
) -> None:
    await fail(client, LIMIT)

    refused = await log_in(client, user.email)
    assert (refused.status_code, refused.json()) == (401, INVALID)
    assert (await log_in(client, new_email())).status_code == 401
    assert failures(superuser, ip_hash(IP)) == LIMIT

    age(superuser, ip_hash(IP), WINDOW - timedelta(seconds=30))
    assert (await log_in(client, user.email)).status_code == 401

    age(superuser, ip_hash(IP), timedelta(seconds=30))
    assert (await log_in(client, user.email)).status_code == 200


async def test_the_right_password_is_accepted_after_19_failures(
    client: AsyncClient, user: Tenant
) -> None:
    await fail(client, LIMIT - 1)

    assert (await log_in(client, user.email)).status_code == 200


async def test_a_lock_is_of_one_ip(client: AsyncClient, user: Tenant) -> None:
    await fail(client, LIMIT)

    assert (await log_in(client, user.email)).status_code == 401
    assert (await log_in(client, user.email, ip=OTHER_IP)).status_code == 200


def test_refused_attempts_do_not_extend_the_lock(
    api: psycopg.Connection, superuser: psycopg.Connection
) -> None:
    key = random_key()
    lock(api, key)
    age(superuser, key, timedelta(minutes=10))
    before = stored(superuser, key)

    assert start(api, key) is False

    assert stored(superuser, key) == before
    age(superuser, key, timedelta(minutes=5))
    assert start(api, key) is True
    assert failures(superuser, key) == 1


def test_the_lock_lasts_from_the_20th_failure(
    api: psycopg.Connection, superuser: psycopg.Connection
) -> None:
    key = random_key()
    for _ in range(LIMIT - 1):
        assert start(api, key) is True
        age(superuser, key, timedelta(seconds=40))
    # The first, 19 * 40 s ago, is 12 min 40 s old
    assert start(api, key) is True

    # The first failure is older than the window by now, but the 20th is not
    age(superuser, key, timedelta(minutes=14))
    assert start(api, key) is False

    age(superuser, key, timedelta(minutes=1))
    assert start(api, key) is True


def test_old_failures_do_not_count(api: psycopg.Connection, superuser: psycopg.Connection) -> None:
    key = random_key()
    assert [start(api, key) for _ in range(LIMIT - 1)] == [True] * (LIMIT - 1)
    age(superuser, key, WINDOW - timedelta(minutes=1))
    # All of them leave the window, though the row has not expired
    superuser.execute(
        "UPDATE app.login_ip_attempts SET failed_at ="
        " ARRAY(SELECT t - interval '1 minute' FROM unnest(failed_at) t ORDER BY t)"
        " WHERE ip_hash = %s",
        (key,),
    )

    assert start(api, key) is True
    assert failures(superuser, key) == 1


def test_what_is_stored(api: psycopg.Connection, superuser: psycopg.Connection) -> None:
    key = random_key()
    for _ in range(3):
        start(api, key)

    row = stored(superuser, key)
    assert row is not None
    failed_at, expires_at = row
    assert len(failed_at) == 3
    assert failed_at == sorted(failed_at)
    assert abs(failed_at[-1] - datetime.now(UTC)) < timedelta(minutes=1)
    assert expires_at == failed_at[-1] + WINDOW


# --- What does not clear the failures ---


async def test_a_success_does_not_clear_the_ip_s_failures(
    client: AsyncClient, superuser: psycopg.Connection, user: Tenant
) -> None:
    await fail(client, LIMIT - 1)

    assert (await log_in(client, user.email)).status_code == 200

    # The success was an attempt too, and is the 20th
    assert failures(superuser, ip_hash(IP)) == LIMIT
    assert (await log_in(client, user.email)).status_code == 401


def test_a_session_or_a_new_password_clears_no_ip_failures(
    owner: psycopg.Connection,
    api: psycopg.Connection,
    superuser: psycopg.Connection,
    tenants: Tenants,
) -> None:
    key = random_key()
    lock(api, key)

    new_session(tenants, tenants.a)
    owner.execute("SELECT app.user_set_password(%s, 'new hash')", (tenants.a.email,))

    assert failures(superuser, key) == LIMIT
    assert start(api, key) is False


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
    assert failures(superuser, ip_hash(IP)) == 1


# --- With the limit per email ---


async def test_an_ip_lock_does_not_count_the_email(
    client: AsyncClient, api: psycopg.Connection, superuser: psycopg.Connection, user: Tenant
) -> None:
    lock(api, ip_hash(IP))
    unknown = new_email()

    for email in (user.email, unknown, user.email):
        assert (await log_in(client, email, "not the password")).status_code == 401

    assert email_failures(superuser, user.email) == 0
    assert email_failures(superuser, unknown) == 0
    assert email_rows(superuser) == 0
    # The email is free from another IP
    assert (await log_in(client, user.email, ip=OTHER_IP)).status_code == 200


async def test_an_email_lock_still_counts_the_ip(
    client: AsyncClient, superuser: psycopg.Connection, user: Tenant
) -> None:
    for _ in range(8):
        response = await log_in(client, user.email, "not the password")
        assert (response.status_code, response.json()) == (401, INVALID)

    assert email_failures(superuser, user.email) == 5
    assert failures(superuser, ip_hash(IP)) == 8


# --- One answer ---


async def test_wrong_password_and_locked_ip_look_the_same(
    client: AsyncClient,
    api: psycopg.Connection,
    user: Tenant,
    stored_hash: str,
    verified: list[str],
) -> None:
    lock(api, ip_hash(IP))

    responses = [
        await log_in(client, user.email, "not the password", ip=OTHER_IP),
        await log_in(client, user.email),
        await log_in(client, new_email()),
    ]

    for response in responses:
        assert response.status_code == 401
        assert response.content == responses[0].content
        assert response.headers.raw == responses[0].headers.raw
        assert COOKIE not in response.headers.get("set-cookie", "")
    assert responses[0].json() == INVALID
    # One verification each, with the same parameters; not against the user's hash when locked
    assert len(verified) == 3
    assert verified[0] == stored_hash
    assert verified[1] != stored_hash
    parameters = [re.sub(r"\$[^$]+\$[^$]+$", "", password_hash) for password_hash in verified]
    assert parameters == [parameters[0]] * 3


async def test_a_locked_ip_logs_nobody_in_whatever_the_verification_says(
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
    lock(api, ip_hash(IP))

    assert (await log_in(client, user.email)).status_code == 401

    assert len(hashes) == 1
    assert hashes[0] != stored_hash
    sessions = owner.execute("SELECT 1 FROM app.sessions WHERE user_id = %s", (user.id,)).fetchall()
    assert sessions == []


# --- Attempts at the same time ---


async def test_of_40_attempts_at_once_20_are_verified(
    client: AsyncClient,
    owner: psycopg.Connection,
    superuser: psycopg.Connection,
    stored_hash: str,
    verified: list[str],
) -> None:
    users = [create_user(owner, f"ip-many-{uuid4()}@example.com", stored_hash) for _ in range(40)]
    try:
        responses = await asyncio.gather(
            *(log_in(client, user.email, "not the password") for user in users)
        )
    finally:
        owner.execute("DELETE FROM app.users WHERE id = ANY(%s)", ([u.id for u in users],))

    assert {response.status_code for response in responses} == {401}
    assert len(verified) == 40
    assert verified.count(stored_hash) == LIMIT
    assert failures(superuser, ip_hash(IP)) == LIMIT
    # Only the emails of the attempts the IP allowed are counted
    assert email_rows(superuser) == LIMIT


# --- Pruning and the size of a row ---


def expired(api: psycopg.Connection, superuser: psycopg.Connection, count: int) -> list[bytes]:
    keys = [random_key() for _ in range(count)]
    for key in keys:
        start(api, key)
    for key in keys:
        age(superuser, key, WINDOW)
    return keys


def test_expired_rows_are_pruned(api: psycopg.Connection, superuser: psycopg.Connection) -> None:
    old = expired(api, superuser, 3)
    live, locked, new = random_key(), random_key(), random_key()
    start(superuser, live)
    lock(superuser, locked)

    start(api, new)

    assert [stored(superuser, key) for key in old] == [None] * 3
    assert [failures(superuser, key) for key in (live, locked, new)] == [1, LIMIT, 1]


def test_a_refused_attempt_prunes_too(
    api: psycopg.Connection, superuser: psycopg.Connection
) -> None:
    key = random_key()
    lock(api, key)
    (old,) = expired(api, superuser, 1)

    assert start(api, key) is False
    assert stored(superuser, old) is None


def test_pruning_does_not_wait_for_a_locked_row(
    api: psycopg.Connection, migrated_db: TestDatabase, superuser: psycopg.Connection
) -> None:
    held, free = expired(api, superuser, 2)

    with (
        psycopg.connect(migrated_db.api_url, options=SOON, autocommit=True) as other,
        superuser.transaction(),
    ):
        superuser.execute(
            "SELECT 1 FROM app.login_ip_attempts WHERE ip_hash = %s FOR UPDATE", (held,)
        )
        assert start(other, random_key()) is True

    assert stored(superuser, held) is not None
    assert stored(superuser, free) is None


def test_a_second_attempt_of_one_ip_waits_for_the_first(
    migrated_db: TestDatabase, superuser: psycopg.Connection
) -> None:
    """Counted atomically: the second sees the first's failure, not a copy of the row."""
    key = random_key()
    with (
        psycopg.connect(migrated_db.api_url) as one,
        psycopg.connect(migrated_db.api_url, autocommit=True) as two,
    ):
        for _ in range(LIMIT - 1):
            start(one, key)
        one.commit()
        assert start(one, key) is True
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(start, two, key)
            wait_until_blocked(superuser, two)
            one.commit()
            assert waiting.result(timeout=30) is False

    assert failures(superuser, key) == LIMIT


def test_the_array_never_exceeds_20(api: psycopg.Connection, superuser: psycopg.Connection) -> None:
    key = random_key()
    lock(api, key)
    for _ in range(5):
        assert start(api, key) is False
    assert failures(superuser, key) == LIMIT

    with pytest.raises(CheckViolation):
        superuser.execute(
            "INSERT INTO app.login_ip_attempts VALUES"
            " (%s, ARRAY(SELECT now() FROM generate_series(1, 21)), now() + interval '15 min')",
            (random_key(),),
        )


@pytest.mark.parametrize("size", [0, 31, 33])
def test_a_key_is_32_bytes(superuser: psycopg.Connection, size: int) -> None:
    with pytest.raises(CheckViolation):
        superuser.execute(
            "INSERT INTO app.login_ip_attempts VALUES (%s, ARRAY[now()], now())", (bytes(size),)
        )


# --- Which IP it is ---


async def test_addresses_in_one_64_share_a_row(
    client: AsyncClient, superuser: psycopg.Connection
) -> None:
    await fail(client, 2, "2001:db8:1:2::1")
    await fail(client, 1, "2001:db8:1:2:abcd::9")
    await fail(client, 1, "2001:db8:1:3::1")

    assert failures(superuser, ip_hash("2001:db8:1:2::1")) == 3
    assert failures(superuser, ip_hash("2001:db8:1:3::1")) == 1
    assert ip_rows(superuser) == 2


async def test_an_ipv4_mapped_address_is_its_ipv4_address(
    client: AsyncClient, superuser: psycopg.Connection
) -> None:
    await fail(client, 1, IP)
    await fail(client, 1, f"::ffff:{IP}")

    assert failures(superuser, ip_hash(IP)) == 2
    assert ip_rows(superuser) == 1


async def test_what_is_not_an_address_shares_one_row(
    client: AsyncClient, superuser: psycopg.Connection
) -> None:
    for header in ("not an address", f"{IP}, {OTHER_IP}", "999.1.1.1"):
        await fail(client, 1, header)

    invalid = client_ip_hash(INVALID_BUCKET, TEST_LOGIN_IP_KEY.encode())
    assert failures(superuser, invalid) == 3
    assert ip_rows(superuser) == 1


async def test_the_row_holds_neither_the_address_nor_its_plain_hash(
    client: AsyncClient, superuser: psycopg.Connection
) -> None:
    await fail(client, 1)

    rows = superuser.execute("SELECT ip_hash, t::text FROM app.login_ip_attempts t").fetchall()
    assert [row[0] for row in rows] == [ip_hash(IP)]
    assert IP not in rows[0][1]
    assert sha256(IP).hex() not in rows[0][1]


# --- Without X-Client-IP ---


async def test_without_x_client_ip_no_ip_limit_applies_when_not_required(
    client: AsyncClient, superuser: psycopg.Connection, user: Tenant
) -> None:
    for header in (None, "", "   "):
        for _ in range(LIMIT // 2 + 1):
            response = await log_in(client, new_email(), "not the password", ip=header)
            assert (response.status_code, response.json()) == (401, INVALID)

    assert (await log_in(client, user.email, ip=None)).status_code == 200
    assert ip_rows(superuser) == 0


async def test_without_x_client_ip_a_login_is_refused_when_required(
    strict: AsyncClient,
    superuser: psycopg.Connection,
    user: Tenant,
    verified: list[str],
    logs: Logs,
) -> None:
    for header in (None, "", "   "):
        response = await log_in(strict, user.email, ip=header)
        assert response.status_code == 503
        assert response.json()["detail"] == "unavailable"
        assert COOKIE not in response.headers.get("set-cookie", "")

    assert verified == []
    assert ip_rows(superuser) == 0
    assert email_rows(superuser) == 0
    events = [line for line in logs.lines() if line.get("event") == "client_ip_missing"]
    assert len(events) == 3
    assert [line["status"] for line in logs.requests()] == [503] * 3


async def test_with_x_client_ip_a_login_works_when_required(
    strict: AsyncClient, superuser: psycopg.Connection, user: Tenant
) -> None:
    assert (await log_in(strict, user.email, "not the password")).status_code == 401
    assert (await log_in(strict, user.email)).status_code == 200

    assert failures(superuser, ip_hash(IP)) == 2


SPOOFED = {
    "X-Forwarded-For": "198.51.100.9",
    "X-Real-IP": "198.51.100.9",
    "Forwarded": "for=198.51.100.9",
}


async def test_a_client_s_own_x_forwarded_for_never_counts(
    client: AsyncClient, superuser: psycopg.Connection
) -> None:
    for _ in range(3):
        response = await log_in(client, new_email(), "not the password", None, SPOOFED)
        assert response.status_code == 401

    assert ip_rows(superuser) == 0


async def test_a_client_s_own_x_forwarded_for_is_no_client_ip(
    strict: AsyncClient, superuser: psycopg.Connection
) -> None:
    response = await log_in(strict, new_email(), "not the password", None, SPOOFED)

    assert response.status_code == 503
    assert ip_rows(superuser) == 0


async def test_x_forwarded_for_does_not_change_whose_ip_it_is(
    client: AsyncClient, superuser: psycopg.Connection
) -> None:
    for i in range(3):
        headers = {"X-Forwarded-For": f"198.51.100.{i}"}
        assert (await log_in(client, new_email(), "x", IP, headers)).status_code == 401

    assert failures(superuser, ip_hash(IP)) == 3
    assert ip_rows(superuser) == 1


# --- Logs ---


def forms(address: str) -> set[str]:
    """Every way the logs could hold an address, its bucket, or its hash."""
    parsed = ipaddress.ip_address(address)
    bucket = client_ip_bucket(address)
    assert bucket is not None
    key = ip_hash(address)
    found = {address, str(parsed), parsed.exploded, bucket, key.hex(), key.hex().upper()}
    found |= {base64.b64encode(key).decode(), sha256(address).hex(), sha256(bucket).hex()}
    if isinstance(parsed, ipaddress.IPv6Address):
        # The /64's prefix, without its length
        found.add(bucket.split("/")[0].rstrip(":"))
    return found


async def test_no_log_line_has_the_address_its_bucket_its_hash_or_the_key(
    client: AsyncClient, user: Tenant, logs: Logs
) -> None:
    addresses = [IP, "2001:db8:1:2::77"]
    for address in addresses:
        await fail(client, LIMIT, address)
        # Refused by the IP's lock, with the right password
        assert (await log_in(client, user.email, ip=address)).status_code == 401

    for address in addresses:
        for form in forms(address):
            assert form not in logs.text, form
    assert TEST_LOGIN_IP_KEY not in logs.text
    events = [line for line in logs.lines() if line.get("event") == "login_ip_locked"]
    assert len(events) == 2
    for event in events:
        assert set(event) == LOCKED_EVENT_FIELDS


# --- Access ---


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM app.login_ip_attempts",
        "INSERT INTO app.login_ip_attempts VALUES (''::bytea, '{}', now())",
        "UPDATE app.login_ip_attempts SET expires_at = now()",
        "DELETE FROM app.login_ip_attempts",
    ],
)
def test_api_has_no_access_to_the_table(api: psycopg.Connection, statement: str) -> None:
    with pytest.raises(InsufficientPrivilege, match="permission denied for table"):
        api.execute(statement.encode())
