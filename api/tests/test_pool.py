"""The pool of a warm api: dead connections are replaced, and idle means no queries."""

import asyncio
from datetime import datetime

import psycopg
import pytest

from conftest import Tenants, TestDatabase, as_cookie, new_token, running_app
from database import TEST_DATABASE

TAGS = "/api/tags"


def terminate_api_connections(superuser_url: str) -> int:
    """End every connection of the api role to the test database, as Neon does when it sleeps.

    Returns how many ended within the wait: a termination that timed out does not count.
    """
    with psycopg.connect(superuser_url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT count(*) FILTER (WHERE pg_terminate_backend(pid, 1000)) FROM pg_stat_activity"
            " WHERE usename = 'journey_api' AND datname = %s AND pid <> pg_backend_pid()",
            (TEST_DATABASE,),
        ).fetchone()
    assert row is not None
    return int(row[0])


async def test_a_request_succeeds_after_every_connection_is_terminated(
    migrated_db: TestDatabase, tenants: Tenants, monkeypatch: pytest.MonkeyPatch
) -> None:
    cookie = as_cookie(new_token(tenants, tenants.a))
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)

    async with running_app(raise_app_exceptions=True) as client:
        assert (await client.get(TAGS, headers=cookie)).status_code == 200
        assert terminate_api_connections(migrated_db.superuser_url) >= 1

        response = await client.get(TAGS, headers=cookie)

    # The checkout check replaces the dead connection before the request uses it
    assert response.status_code == 200, response.text


def last_api_activity(superuser_url: str) -> tuple[datetime, datetime | None]:
    """The database's clock, and the latest moment a backend of the api role did anything.

    Each call is its own transaction, so pg_stat_activity is not an old snapshot.
    """
    with psycopg.connect(superuser_url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT clock_timestamp(),"
            " max(greatest(backend_start, xact_start, query_start, state_change))"
            " FROM pg_stat_activity WHERE usename = 'journey_api' AND datname = %s",
            (TEST_DATABASE,),
        ).fetchone()
    assert row is not None
    return row[0], row[1]


async def test_an_idle_app_does_not_query_the_database(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)

    async with running_app(raise_app_exceptions=True) as client:
        assert (await client.get("/api/health")).status_code == 200
        # Lets the pool finish what the request started
        await asyncio.sleep(0.5)
        start, before = last_api_activity(migrated_db.superuser_url)
        assert before is not None, "the pool keeps a connection open"

        # The event loop runs meanwhile, so any task of the pool would run too
        await asyncio.sleep(10)
        _, after = last_api_activity(migrated_db.superuser_url)

    # No backend of the api started a connection, a transaction or a query while idle
    assert after is not None
    assert after <= start, f"the api used the database at {after}, while idle since {start}"
