import asyncio
import time
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager

import psycopg
import pytest
from httpx import AsyncClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.errors import InsufficientPrivilege

from conftest import TestDatabase, running_app

OK = {"status": "ok", "db": "ok"}
DEGRADED = {"status": "degraded", "db": "unavailable"}


@pytest.fixture
def no_migrations(migrated_db: TestDatabase) -> Iterator[None]:
    with psycopg.connect(migrated_db.owner_url, autocommit=True) as conn:
        rows = conn.execute("DELETE FROM public.alembic_version RETURNING version_num").fetchall()
        assert len(rows) == 1
        yield
        conn.execute("INSERT INTO public.alembic_version VALUES (%s)", rows[0])


@pytest.fixture
def blocked_health_check(migrated_db: TestDatabase) -> Iterator[None]:
    """Make app.health_check() wait on a lock."""
    with psycopg.connect(migrated_db.owner_url) as conn:
        conn.execute("LOCK TABLE public.alembic_version IN ACCESS EXCLUSIVE MODE")
        yield
        conn.rollback()


@asynccontextmanager
async def freezable_proxy(url: str) -> AsyncGenerator[tuple[str, asyncio.Event]]:
    """A URL through a proxy that passes data only while the event is set."""
    parts = conninfo_to_dict(url)
    flowing = asyncio.Event()
    flowing.set()

    async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while data := await reader.read(65536):
                await flowing.wait()
                writer.write(data)
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        db_reader, db_writer = await asyncio.open_connection(
            str(parts["host"]), int(parts.get("port") or 5432)
        )
        await asyncio.gather(pipe(reader, db_writer), pipe(db_reader, writer))

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    try:
        yield (
            make_conninfo(url, host="127.0.0.1", port=server.sockets[0].getsockname()[1]),
            flowing,
        )
    finally:
        flowing.set()
        server.close()


async def test_health_is_ok_without_credentials(client: AsyncClient) -> None:
    response = await client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == OK


async def test_health_is_degraded_when_the_pool_cannot_connect(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Port 1 refuses connections
    monkeypatch.setenv("JOURNEY_DATABASE_URL", make_conninfo(migrated_db.api_url, port=1))

    async with running_app() as client:
        start = time.monotonic()
        response = await client.get("/api/health")
        elapsed = time.monotonic() - start

    assert response.status_code == 503
    assert response.json() == DEGRADED
    assert elapsed < 3


@pytest.mark.usefixtures("blocked_health_check")
async def test_health_is_degraded_when_the_database_is_slow(client: AsyncClient) -> None:
    start = time.monotonic()
    response = await client.get("/api/health")
    elapsed = time.monotonic() - start

    assert response.status_code == 503
    assert response.json() == DEGRADED
    assert elapsed < 3


async def test_health_answers_in_time_when_the_database_freezes(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with freezable_proxy(migrated_db.api_url) as (url, flowing):
        monkeypatch.setenv("JOURNEY_DATABASE_URL", url)
        async with running_app() as client:
            assert (await client.get("/api/health")).status_code == 200

            flowing.clear()
            start = time.monotonic()
            response = await client.get("/api/health")
            elapsed = time.monotonic() - start

            assert response.status_code == 503
            assert response.json() == DEGRADED
            assert elapsed < 3

            flowing.set()
            assert (await client.get("/api/health")).status_code == 200


@pytest.mark.usefixtures("no_migrations")
async def test_health_is_degraded_without_migrations(client: AsyncClient) -> None:
    response = await client.get("/api/health")

    assert response.status_code == 503
    assert response.json() == DEGRADED


async def test_health_survives_lost_connections(
    client: AsyncClient, migrated_db: TestDatabase
) -> None:
    assert (await client.get("/api/health")).status_code == 200
    with psycopg.connect(migrated_db.superuser_url, autocommit=True) as conn:
        killed = conn.execute(
            "SELECT pg_terminate_backend(pid, 1000) FROM pg_stat_activity"
            " WHERE usename = 'journey_api' AND datname = 'journey_test'"
        ).fetchall()
    assert killed

    response = await client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == OK


async def test_health_declares_both_responses(client: AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()

    operation = spec["paths"]["/api/health"]["get"]
    assert "security" not in operation
    for status in ("200", "503"):
        schema = operation["responses"][status]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/Health"}


def test_api_can_execute_health_check(migrated_db: TestDatabase) -> None:
    with psycopg.connect(migrated_db.api_url) as conn:
        assert conn.execute("SELECT app.health_check()").fetchone() == (True,)


def test_api_cannot_read_alembic_version(migrated_db: TestDatabase) -> None:
    with (
        psycopg.connect(migrated_db.api_url) as conn,
        pytest.raises(InsufficientPrivilege, match="permission denied for table alembic_version"),
    ):
        conn.execute("SELECT * FROM public.alembic_version")
