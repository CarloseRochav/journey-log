import hashlib
import os
import secrets
from collections.abc import AsyncGenerator, AsyncIterator, Generator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import psycopg
import pytest
from httpx import ASGITransport, AsyncClient
from psycopg import sql
from psycopg.types.json import Jsonb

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


@dataclass(frozen=True)
class Tenant:
    id: UUID
    email: str


@dataclass(frozen=True)
class Tenants:
    """Two users, and connections that act as them."""

    a: Tenant
    b: Tenant
    api_url: str

    @contextmanager
    def as_user(self, tenant: Tenant) -> Generator[psycopg.Connection]:
        """One transaction as the API role, set up the way the API does it."""
        with psycopg.connect(self.api_url) as conn:
            conn.execute("SELECT set_config('app.user_id', %s, true)", (str(tenant.id),))
            yield conn


def create_user(owner: psycopg.Connection, email: str) -> Tenant:
    payload = {"email": email, "password_hash": "not a hash", "timezone": "Etc/UTC"}
    row = owner.execute("SELECT app.user_create(%s)", (Jsonb(payload),)).fetchone()
    assert row is not None
    return Tenant(id=row[0], email=email)


def new_session(tenants: Tenants, tenant: Tenant) -> bytes:
    token_hash = hashlib.sha256(secrets.token_bytes()).digest()
    with tenants.as_user(tenant) as conn:
        conn.execute("SELECT app.session_create(%s)", (token_hash,))
    return token_hash


def session_user(conn: psycopg.Connection, token_hash: bytes) -> tuple[object, ...] | None:
    return conn.execute("SELECT * FROM app.session_get(%s)", (token_hash,)).fetchone()


def password_hash(owner: psycopg.Connection, tenant: Tenant) -> str:
    row = owner.execute(
        "SELECT password_hash FROM app.user_get_by_email(%s)", (tenant.email,)
    ).fetchone()
    assert row is not None
    return row[0]


@pytest.fixture
def owner(migrated_db: TestDatabase) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_db.owner_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def api(migrated_db: TestDatabase) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_db.api_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def tenants(migrated_db: TestDatabase, owner: psycopg.Connection) -> Iterator[Tenants]:
    a = create_user(owner, f"a-{uuid4()}@example.com")
    b = create_user(owner, f"b-{uuid4()}@example.com")
    yield Tenants(a=a, b=b, api_url=migrated_db.api_url)
    owner.execute("DELETE FROM app.users WHERE id = ANY(%s)", ([a.id, b.id],))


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
