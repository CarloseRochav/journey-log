from collections.abc import AsyncIterator, Iterator

import psycopg
import pytest
from fastapi import FastAPI, HTTPException
from httpx import AsyncClient
from psycopg import AsyncConnection

from conftest import Tenant, Tenants, TestDatabase, create_user, new_token, running_app
from journey_api.auth.deps import CurrentUser, DbConn
from journey_api.db import PoolDep
from journey_api.main import lifespan

SETTINGS = """
SELECT coalesce(current_setting('app.user_id', true), ''), current_setting('TimeZone'),
  pg_backend_pid()
"""

# The constraint is checked at commit
PROBE = """
CREATE TABLE app.probe (n int UNIQUE DEFERRABLE INITIALLY DEFERRED);
CREATE FUNCTION app.probe_add(p_n int) RETURNS void
  LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
  AS $$ INSERT INTO app.probe VALUES (p_n) $$;
GRANT EXECUTE ON FUNCTION app.probe_add(int) TO journey_api;
"""

app = FastAPI(lifespan=lifespan)


async def settings_of(conn: AsyncConnection) -> list[str | int]:
    row = await (await conn.execute(SETTINGS)).fetchone()
    assert row is not None
    return list(row)


async def add(conn: AsyncConnection) -> None:
    await conn.execute("SELECT app.probe_add(1)")


@app.get("/settings")
async def get_settings(conn: DbConn) -> list[str | int]:
    return await settings_of(conn)


@app.get("/without-user")
async def get_without_user(pool: PoolDep) -> list[str | int]:
    async with pool.connection() as conn:
        return await settings_of(conn)


@app.post("/add")
async def add_once(conn: DbConn) -> None:
    await add(conn)


@app.post("/add-twice")
async def add_twice(conn: DbConn) -> None:
    await add(conn)
    await add(conn)


@app.post("/add-and-crash")
async def add_and_crash(conn: DbConn) -> None:
    await add(conn)
    raise RuntimeError("crash")


@app.post("/add-and-refuse")
async def add_and_refuse(conn: DbConn) -> None:
    await add(conn)
    raise HTTPException(409)


@app.post("/add-and-invalid-response")
async def add_and_invalid_response(conn: DbConn) -> int:
    await add(conn)
    return "not a number"  # pyright: ignore[reportReturnType]  # fails in FastAPI, after the handler


@app.post("/add-and-swallow")
async def add_and_swallow(conn: DbConn) -> None:
    await add(conn)
    try:
        await conn.execute("SELECT 1 / 0")
    except psycopg.Error:
        pass


@app.post("/add-and-recover")
async def add_and_recover(conn: DbConn) -> None:
    await add(conn)
    try:
        async with conn.transaction():
            await conn.execute("SELECT 1 / 0")
    except psycopg.Error:
        pass


@app.post("/commit-inside")
async def commit_inside(conn: DbConn) -> None:
    await add(conn)
    await conn.commit()


@app.get("/user")
async def get_user(user: CurrentUser, conn: DbConn) -> str:
    return user.email


@pytest.fixture
def probe(owner: psycopg.Connection) -> Iterator[None]:
    owner.execute(PROBE)
    yield
    owner.execute("DROP FUNCTION app.probe_add; DROP TABLE app.probe")


@pytest.fixture
def far_away(owner: psycopg.Connection) -> Iterator[Tenant]:
    user = create_user(owner, "far-away@example.com", timezone="Pacific/Kiritimati")
    yield user
    owner.execute("DELETE FROM app.users WHERE id = %s", (user.id,))


@pytest.fixture
async def client(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)
    async with running_app(app) as client:
        # One connection: every request reuses it, and a request that takes a second one
        # while it holds the first fails
        await app.state.pool.resize(1, 1)
        app.state.pool.timeout = 3
        yield client


@pytest.fixture
def logged_in(client: AsyncClient, tenants: Tenants) -> AsyncClient:
    client.headers["Cookie"] = f"journey_session={new_token(tenants, tenants.a)}"
    return client


def rows(owner: psycopg.Connection) -> int:
    row = owner.execute("SELECT count(*) FROM app.probe").fetchone()
    assert row is not None
    return row[0]


async def test_user_and_time_zone_are_set_for_one_request_only(
    client: AsyncClient, tenants: Tenants, far_away: Tenant
) -> None:
    as_far_away = {"Cookie": f"journey_session={new_token(tenants, far_away)}"}
    as_a = {"Cookie": f"journey_session={new_token(tenants, tenants.a)}"}
    default = (await client.get("/without-user")).json()
    pid = default[2]
    assert default[1] != "Pacific/Kiritimati"

    first = (await client.get("/settings", headers=as_far_away)).json()
    after = (await client.get("/without-user")).json()
    second = (await client.get("/settings", headers=as_a)).json()

    assert first == [str(far_away.id), "Pacific/Kiritimati", pid]
    assert after == ["", default[1], pid]
    assert second == [str(tenants.a.id), "Etc/UTC", pid]


async def test_without_a_session_there_is_no_connection(client: AsyncClient) -> None:
    response = await client.get("/settings")

    assert response.status_code == 401


async def test_user_and_connection_in_one_handler(logged_in: AsyncClient, tenants: Tenants) -> None:
    assert (await logged_in.get("/user")).json() == tenants.a.email


@pytest.mark.usefixtures("probe")
@pytest.mark.parametrize("path", ["/add", "/add-and-recover"])
async def test_success_commits(
    logged_in: AsyncClient, owner: psycopg.Connection, path: str
) -> None:
    assert (await logged_in.post(path)).status_code == 200
    assert rows(owner) == 1


@pytest.mark.usefixtures("probe")
@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/add-and-crash", 500),
        ("/add-and-refuse", 409),
        ("/add-and-invalid-response", 500),
        # The commit fails
        ("/add-twice", 500),
        # Postgres would answer this commit with a rollback, without an error
        ("/add-and-swallow", 500),
        # It would also end the transaction that has the user
        ("/commit-inside", 500),
    ],
)
async def test_failure_rolls_back_and_is_not_answered_with_success(
    logged_in: AsyncClient, owner: psycopg.Connection, path: str, status: int
) -> None:
    assert (await logged_in.post(path)).status_code == status
    assert rows(owner) == 0

    # The connection is usable again, without the user
    response = await logged_in.get("/without-user")
    assert response.status_code == 200
    assert response.json()[0] == ""
