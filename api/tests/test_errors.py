"""Error answers: 500 and 503 with the request ID and nothing else, expected errors as before."""

import time
from collections.abc import Awaitable, Callable
from typing import cast
from uuid import uuid4

import psycopg
import pytest
from httpx import AsyncClient, Response
from psycopg import AsyncConnection, errors, sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import PoolTimeout

from conftest import (
    Logs,
    Session,
    Tenants,
    TestDatabase,
    as_cookie,
    assert_rejected,
    new_token,
    running_app,
)
from journey_api.db import POOL_TIMEOUT_SECONDS, create_pool
from journey_api.entries import service as entries_service
from journey_api.errors import RETRY_AFTER_SECONDS, is_unavailable
from metrics import WATER

TAGS = "/api/tags"

type Tags = Callable[[AsyncConnection], Awaitable[list[str]]]


def plant() -> str:
    """Text that must appear in no response and no log line."""
    return f"plant{uuid4().hex}"


def only_request(logs: Logs) -> dict[str, object]:
    (line,) = logs.requests()
    return line


def replace_tags(monkeypatch: pytest.MonkeyPatch, tags: Tags) -> None:
    monkeypatch.setattr(entries_service, "tags", tags)


def raising_sql(sqlstate: str, message: str) -> Tags:
    """A service whose query fails on the server with this SQLSTATE."""

    async def tags(conn: AsyncConnection) -> list[str]:
        await conn.execute(
            sql.SQL("DO $$ BEGIN RAISE EXCEPTION USING MESSAGE = {}, ERRCODE = {}; END $$").format(
                sql.Literal(message), sql.Literal(sqlstate)
            )
        )
        raise AssertionError("unreachable")

    return tags


def assert_answer(response: Response, status: int, detail: str, logs: Logs) -> None:
    """The body has the detail and the request ID of the request's log line, nothing else."""
    assert response.status_code == status, response.text
    request_id = response.headers["x-request-id"]
    assert response.json() == {"detail": detail, "request_id": request_id}
    line = only_request(logs)
    assert (line["status"], line["request_id"]) == (status, request_id)
    assert "exception" in line


# 500


async def test_an_unexpected_error_is_a_500_with_the_request_id(
    migrated_db: TestDatabase,
    tenants: Tenants,
    logs: Logs,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = plant()

    async def crashing(conn: AsyncConnection) -> list[str]:
        raise RuntimeError(secret)

    replace_tags(monkeypatch, crashing)
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)

    # An error that left the middleware would fail the request here
    async with running_app(raise_app_exceptions=True) as client:
        response = await client.get(TAGS, headers=as_cookie(new_token(tenants, tenants.a)))

    assert_answer(response, 500, "internal_error", logs)
    assert only_request(logs)["level"] == "ERROR"
    assert secret not in response.text
    assert secret not in logs.text
    # Only the request's line: nothing printed the error again
    assert len(logs.lines()) == 1


async def test_a_query_error_of_the_server_is_a_500(
    a: Session, logs: Logs, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = plant()
    # lock_not_available is an OperationalError, as connection errors are
    replace_tags(monkeypatch, raising_sql("55P03", secret))

    response = await a.send("GET", TAGS)

    assert_answer(response, 500, "internal_error", logs)
    assert secret not in response.text


async def test_an_error_psycopg_raises_itself_is_a_500(
    a: Session, logs: Logs, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def missing_parameter(conn: AsyncConnection) -> list[str]:
        await conn.execute("SELECT %s", ())
        raise AssertionError("unreachable")

    replace_tags(monkeypatch, missing_parameter)

    response = await a.send("GET", TAGS)

    assert_answer(response, 500, "internal_error", logs)


# Expected errors are as before


async def test_expected_errors_and_validation_are_unchanged(a: Session) -> None:
    assert (await a.send("POST", "/api/metrics", WATER)).status_code == 201

    exists = await a.send("POST", "/api/metrics", WATER)
    invalid = await a.send("POST", "/api/metrics", {**WATER, "key": "other", "name": " "})
    rejected = await a.send("POST", "/api/metrics", {"key": 1})

    assert (exists.status_code, exists.json()) == (409, {"detail": "key_exists"})
    assert (invalid.status_code, invalid.json()) == (422, {"detail": "invalid_metric"})
    assert_rejected(rejected)
    assert set(rejected.json()) == {"detail"}


# 503


async def test_an_unreachable_database_is_a_503_in_time(
    migrated_db: TestDatabase, logs: Logs, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Port 1 refuses connections
    monkeypatch.setenv("JOURNEY_DATABASE_URL", make_conninfo(migrated_db.api_url, port=1))

    async with running_app(raise_app_exceptions=True) as client:
        start = time.monotonic()
        response = await client.get("/api/auth/me", headers=as_cookie("any"))
        elapsed = time.monotonic() - start

    # Before the app gives up on the attempt, at 15 s
    assert elapsed < 15
    assert response.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
    assert_answer(response, 503, "unavailable", logs)
    line = only_request(logs)
    assert line["level"] == "WARNING"
    exception = cast(dict[str, object], line["exception"])
    assert exception["type"] == "psycopg_pool.PoolTimeout"


async def test_a_connection_the_server_ends_is_a_503(
    a: Session, logs: Logs, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = entries_service.tags
    ended: list[bool] = []

    async def terminated_once(conn: AsyncConnection) -> list[str]:
        if not ended:
            ended.append(True)
            await conn.execute("SELECT pg_terminate_backend(pg_backend_pid())")
            raise AssertionError("unreachable")
        return await original(conn)

    replace_tags(monkeypatch, terminated_once)

    response = await a.send("GET", TAGS)

    assert_answer(response, 503, "unavailable", logs)
    # The pool replaces the connection
    assert (await a.send("GET", TAGS)).status_code == 200


@pytest.mark.parametrize(
    ("error", "unavailable"),
    [
        (psycopg.OperationalError("connection is closed"), True),
        (PoolTimeout("no connection"), True),
        (errors.AdminShutdown(), True),
        (errors.ConnectionFailure(), True),
        (errors.LockNotAvailable(), False),
        (errors.QueryCanceled(), False),
        (errors.DivisionByZero(), False),
        (psycopg.ProgrammingError("missing parameter"), False),
        (psycopg.InterfaceError("no connection"), False),
        (RuntimeError("bug"), False),
    ],
)
def test_only_errors_of_the_connection_are_unavailable(
    error: BaseException, unavailable: bool
) -> None:
    assert is_unavailable(error) is unavailable


def test_a_request_waits_12_s_for_a_connection() -> None:
    # A 10 s connect fits inside it, and the answer still comes before the app's 15 s
    assert POOL_TIMEOUT_SECONDS == 12
    assert create_pool("dbname=none").timeout == POOL_TIMEOUT_SECONDS


def test_a_connection_waits_10_s_for_the_database_to_wake() -> None:
    kwargs = create_pool("dbname=none").kwargs
    assert isinstance(kwargs, dict)
    assert kwargs["connect_timeout"] == 10


async def test_health_keeps_its_own_503(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOURNEY_DATABASE_URL", make_conninfo(migrated_db.api_url, port=1))

    async with running_app() as client:
        response = await client.get("/api/health")

    assert (response.status_code, response.json()) == (
        503,
        {"status": "degraded", "db": "unavailable"},
    )


async def test_a_client_without_a_session_still_gets_401(client: AsyncClient) -> None:
    response = await client.get(TAGS)

    assert (response.status_code, response.json()) == (401, {"detail": "not_authenticated"})
