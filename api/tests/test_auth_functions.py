import secrets
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg.errors import (
    CheckViolation,
    InsufficientPrivilege,
    InvalidParameterValue,
    NotNullViolation,
    UniqueViolation,
)
from psycopg.types.json import Jsonb

import catalog
from conftest import Tenants, new_session, password_hash, session_user, sha256
from exports import fill, revise

LIFETIME = timedelta(days=30)


def age(owner: psycopg.Connection, token_hash: bytes, by: timedelta) -> None:
    """Make a session look as if it was last used that long ago."""
    cursor = owner.execute(
        "UPDATE app.sessions SET last_seen_at = last_seen_at - %s, expires_at = expires_at - %s"
        " WHERE token_hash = %s",
        (by, by, token_hash),
    )
    assert cursor.rowcount == 1


def times(owner: psycopg.Connection, token_hash: bytes) -> tuple[datetime, datetime] | None:
    row = owner.execute(
        "SELECT last_seen_at, expires_at FROM app.sessions WHERE token_hash = %s", (token_hash,)
    ).fetchone()
    return None if row is None else (row[0], row[1])


def test_email_is_unique_in_any_case(owner: psycopg.Connection, tenants: Tenants) -> None:
    payload = {"email": tenants.a.email.upper(), "password_hash": "x", "timezone": "Etc/UTC"}

    with pytest.raises(UniqueViolation):
        owner.execute("SELECT app.user_create(%s)", (Jsonb(payload),))


@pytest.mark.parametrize("timezone", ["Mars/Olympus", "localtime", "", None])
def test_unknown_time_zone_is_rejected(owner: psycopg.Connection, timezone: str | None) -> None:
    payload = {"email": "zone@example.com", "password_hash": "x", "timezone": timezone}

    with pytest.raises(InvalidParameterValue, match="unknown time zone"):
        owner.execute("SELECT app.user_create(%s)", (Jsonb(payload),))


@pytest.mark.parametrize("missing", ["email", "password_hash"])
def test_user_needs_every_field(owner: psycopg.Connection, missing: str) -> None:
    payload = {"email": "x@example.com", "password_hash": "x", "timezone": "Etc/UTC"}
    del payload[missing]

    with pytest.raises(NotNullViolation):
        owner.execute("SELECT app.user_create(%s)", (Jsonb(payload),))


def test_user_is_found_by_email_in_any_case(api: psycopg.Connection, tenants: Tenants) -> None:
    row = api.execute(
        "SELECT * FROM app.user_get_by_email(%s)", (tenants.a.email.upper(),)
    ).fetchone()

    assert row == (tenants.a.id, tenants.a.email, "not a hash", "Etc/UTC")


def test_unknown_email_returns_no_row(api: psycopg.Connection) -> None:
    rows = api.execute("SELECT * FROM app.user_get_by_email('nobody@example.com')").fetchall()

    assert rows == []


def test_session_needs_a_current_user(api: psycopg.Connection) -> None:
    with pytest.raises(NotNullViolation):
        api.execute("SELECT app.session_create(%s)", (bytes(32),))


def test_session_stores_only_a_sha256(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn, pytest.raises(CheckViolation):
        conn.execute("SELECT app.session_create(%s)", (b"a raw token",))


def test_session_lasts_30_days(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        row = conn.execute("SELECT app.session_create(%s)", (secrets.token_bytes(32),)).fetchone()

    assert row is not None
    assert abs(row[0] - (datetime.now(UTC) + LIFETIME)) < timedelta(minutes=1)


def test_session_belongs_to_its_user(api: psycopg.Connection, tenants: Tenants) -> None:
    a = new_session(tenants, tenants.a)
    b = new_session(tenants, tenants.b)

    assert session_user(api, a) == (tenants.a.id, tenants.a.email, "Etc/UTC")
    assert session_user(api, b) == (tenants.b.id, tenants.b.email, "Etc/UTC")
    assert session_user(api, bytes(32)) is None


def test_the_token_decides_whose_session_it_is(api: psycopg.Connection, tenants: Tenants) -> None:
    """Not the current user: none is known yet when a request arrives."""
    token_hash = new_session(tenants, tenants.a)
    user = [(tenants.a.id, tenants.a.email, "Etc/UTC")]

    for tenant in (tenants.a, tenants.b):
        with tenants.as_user(tenant) as conn:
            assert conn.execute("SELECT * FROM app.session_get(%s)", (token_hash,)).fetchall() == (
                user
            )
    assert api.execute("SELECT * FROM app.session_get(%s)", (token_hash,)).fetchall() == user


def test_expired_session_is_not_returned_or_revived(
    owner: psycopg.Connection, api: psycopg.Connection, tenants: Tenants
) -> None:
    token_hash = new_session(tenants, tenants.a)
    age(owner, token_hash, LIFETIME)
    before = times(owner, token_hash)

    assert session_user(api, token_hash) is None
    assert times(owner, token_hash) == before


def test_new_session_deletes_only_own_expired_sessions(
    owner: psycopg.Connection, tenants: Tenants
) -> None:
    expired = new_session(tenants, tenants.a)
    valid = new_session(tenants, tenants.a)
    of_b = new_session(tenants, tenants.b)
    age(owner, expired, LIFETIME)
    age(owner, of_b, LIFETIME)

    new_session(tenants, tenants.a)

    assert times(owner, expired) is None
    assert times(owner, valid) is not None
    assert times(owner, of_b) is not None


def test_use_extends_a_session_after_an_hour(
    owner: psycopg.Connection, api: psycopg.Connection, tenants: Tenants
) -> None:
    token_hash = new_session(tenants, tenants.a)
    age(owner, token_hash, timedelta(days=29))

    assert session_user(api, token_hash) is not None

    after = times(owner, token_hash)
    assert after is not None
    last_seen, expires = after
    assert abs(last_seen - datetime.now(UTC)) < timedelta(minutes=1)
    assert expires - last_seen == LIFETIME


def test_use_within_an_hour_does_not_write(
    owner: psycopg.Connection, api: psycopg.Connection, tenants: Tenants
) -> None:
    token_hash = new_session(tenants, tenants.a)
    age(owner, token_hash, timedelta(minutes=59))
    before = times(owner, token_hash)

    assert session_user(api, token_hash) is not None
    assert times(owner, token_hash) == before


def test_delete_ends_only_that_session(api: psycopg.Connection, tenants: Tenants) -> None:
    ended = new_session(tenants, tenants.a)
    other = new_session(tenants, tenants.a)

    api.execute("SELECT app.session_delete(%s)", (ended,))
    api.execute("SELECT app.session_delete(%s)", (ended,))  # unknown by now: not an error

    assert session_user(api, ended) is None
    assert session_user(api, other) is not None


def test_set_password_ends_the_sessions_of_that_user(
    owner: psycopg.Connection, api: psycopg.Connection, tenants: Tenants
) -> None:
    of_a = [new_session(tenants, tenants.a), new_session(tenants, tenants.a)]
    of_b = new_session(tenants, tenants.b)

    row = owner.execute(
        "SELECT app.user_set_password(%s, 'new hash')", (tenants.a.email.upper(),)
    ).fetchone()

    assert row == (True,)
    assert password_hash(owner, tenants.a) == "new hash"
    assert password_hash(owner, tenants.b) == "not a hash"
    assert [session_user(api, token_hash) for token_hash in of_a] == [None, None]
    assert session_user(api, of_b) is not None


def test_set_password_of_an_unknown_email_is_false(owner: psycopg.Connection) -> None:
    row = owner.execute("SELECT app.user_set_password('nobody@example.com', 'x')").fetchone()

    assert row == (False,)


@pytest.fixture
def filled(tenants: Tenants, superuser: psycopg.Connection) -> Tenants:
    """Both users with rows in every table with a user, and a session each."""
    for tenant, name, day in (
        (tenants.a, "of_a", date(2026, 3, 1)),
        (tenants.b, "of_b", date(2026, 5, 1)),
    ):
        revise(superuser, tenant, fill(tenants, tenant, name, day).full, name)
    new_session(tenants, tenants.a)
    new_session(tenants, tenants.b)
    return tenants


def login_failures(superuser: psycopg.Connection, email: str) -> int:
    row = superuser.execute(
        "SELECT count(*) FROM app.login_attempts WHERE email_hash = %s", (sha256(email),)
    ).fetchone()
    assert row is not None
    return row[0]


def user_exists(superuser: psycopg.Connection, user_id: object) -> bool:
    row = superuser.execute("SELECT count(*) FROM app.users WHERE id = %s", (user_id,)).fetchone()
    assert row is not None
    return row[0] == 1


def test_delete_user_removes_every_row_of_that_user_only(
    owner: psycopg.Connection, superuser: psycopg.Connection, filled: Tenants
) -> None:
    before_a = catalog.rows_of_user(superuser, filled.a.id)
    before_b = catalog.rows_of_user(superuser, filled.b.id)
    assert before_a, "no tables with a user found"
    assert {t for t, n in before_a.items() if n == 0} == set(), "fill missed a table of a"
    assert {t for t, n in before_b.items() if n == 0} == set(), "fill missed a table of b"

    row = owner.execute("SELECT app.user_delete(%s)", (filled.a.email.upper(),)).fetchone()

    assert row == (True,)
    assert not user_exists(superuser, filled.a.id)
    assert catalog.rows_of_user(superuser, filled.a.id) == dict.fromkeys(before_a, 0)
    assert user_exists(superuser, filled.b.id)
    assert catalog.rows_of_user(superuser, filled.b.id) == before_b


def test_delete_user_clears_only_the_login_failures_of_that_email(
    owner: psycopg.Connection,
    api: psycopg.Connection,
    superuser: psycopg.Connection,
    tenants: Tenants,
) -> None:
    unknown = f"nobody-{uuid4()}@example.com"
    for email in (tenants.a.email, tenants.b.email, unknown):
        api.execute("SELECT app.login_attempt_start(%s)", (email,))
        assert login_failures(superuser, email) == 1

    row = owner.execute("SELECT app.user_delete(%s)", (tenants.a.email.upper(),)).fetchone()

    assert row == (True,)
    assert login_failures(superuser, tenants.a.email) == 0
    assert login_failures(superuser, tenants.b.email) == 1
    assert login_failures(superuser, unknown) == 1


def test_delete_user_of_an_unknown_email_is_false(
    owner: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    row = owner.execute("SELECT app.user_delete('nobody@example.com')").fetchone()

    assert row == (False,)
    assert user_exists(superuser, tenants.a.id)
    assert user_exists(superuser, tenants.b.id)


@pytest.mark.parametrize("query", ["SELECT * FROM app.users", "SELECT * FROM app.sessions"])
def test_api_cannot_read_the_tables(api: psycopg.Connection, query: str) -> None:
    with pytest.raises(InsufficientPrivilege, match="permission denied for table"):
        api.execute(query.encode())


@pytest.mark.parametrize(
    "query",
    [
        "SELECT app.user_create('{}')",
        "SELECT app.user_set_password('a', 'b')",
        "SELECT app.user_delete('a')",
        "SELECT app.current_user_id()",
        "SELECT app.metrics_seed()",
    ],
)
def test_api_cannot_execute_owner_functions(api: psycopg.Connection, query: str) -> None:
    with pytest.raises(InsufficientPrivilege, match="permission denied for function"):
        api.execute(query.encode())
