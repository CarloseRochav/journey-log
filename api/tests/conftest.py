import os
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import psycopg
import pytest
from httpx import ASGITransport, AsyncClient
from psycopg import sql

from database import TEST_DATABASE, require_test_database, run_bootstrap, upgrade_to_head
from journey_api.main import app


@dataclass(frozen=True)
class TestDatabase:
    __test__ = False  # not a test class, despite the name

    owner_url: str
    api_url: str
    superuser_url: str


@pytest.fixture(scope="session")
def migrated_db() -> TestDatabase:
    """journey_test, rebuilt from nothing. Missing settings fail; they never skip."""
    db = TestDatabase(
        owner_url=require_test_database(os.environ["JOURNEY_TEST_OWNER_URL"]),
        api_url=require_test_database(os.environ["JOURNEY_TEST_API_URL"]),
        superuser_url=os.environ["JOURNEY_TEST_SUPERUSER_URL"],
    )
    # From zero: leftovers (edited migrations, default privileges) could hide a failure
    with psycopg.connect(db.superuser_url, autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(TEST_DATABASE))
        )
    run_bootstrap(db.superuser_url)
    upgrade_to_head(db.owner_url)
    return db


@asynccontextmanager
async def running_app() -> AsyncGenerator[AsyncClient]:
    """A client for the app with its lifespan running; ASGITransport does not run it."""
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client


@pytest.fixture
async def client(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)
    async with running_app() as client:
        yield client
