import hashlib
import io
import json
import logging
import os
import secrets
from collections.abc import AsyncGenerator, AsyncIterator, Generator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from psycopg.types.json import Jsonb

from database import TEST_DATABASE, rebuild_database, require_test_database, upgrade_to_head
from journey_api import main
from journey_api.logs import JsonFormatter

COOKIE = "journey_session"
# The key of the client IP's HMAC in every test; the prefix marks it as not for production
TEST_LOGIN_IP_KEY = "dev-only-test-login-ip-key-0123456789abcdef"


@pytest.fixture(autouse=True)
def app_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The settings every start of the app needs, whichever test starts it.

    As in Compose: a dev key, and no IP limit without X-Client-IP. Outside Azure.
    """
    monkeypatch.setenv("JOURNEY_LOGIN_IP_KEY", TEST_LOGIN_IP_KEY)
    monkeypatch.setenv("JOURNEY_REQUIRE_CLIENT_IP", "false")
    monkeypatch.delenv("CONTAINER_APP_NAME", raising=False)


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
    rebuild_database(db.superuser_url)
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


def create_user(
    owner: psycopg.Connection,
    email: str,
    password_hash: str = "not a hash",
    timezone: str = "Etc/UTC",
) -> Tenant:
    payload = {"email": email, "password_hash": password_hash, "timezone": timezone}
    row = owner.execute("SELECT app.user_create(%s)", (Jsonb(payload),)).fetchone()
    assert row is not None
    return Tenant(id=row[0], email=email)


@contextmanager
def raises_code(sqlstate: str, code: str) -> Generator[None]:
    """The block fails with an expected error of the app, such as JL409 key_exists."""
    with pytest.raises(psycopg.DatabaseError) as error:
        yield
    assert (error.value.sqlstate, error.value.diag.message_primary) == (sqlstate, code)


@pytest.fixture
def superuser(migrated_db: TestDatabase) -> Iterator[psycopg.Connection]:
    """Sees the rows of every user; the owner does not, because of FORCE RLS."""
    with psycopg.connect(migrated_db.superuser_url, dbname=TEST_DATABASE, autocommit=True) as conn:
        yield conn


def new_token(tenants: Tenants, tenant: Tenant) -> str:
    """The cookie value of a new session."""
    token = secrets.token_urlsafe(32)
    with tenants.as_user(tenant) as conn:
        conn.execute("SELECT app.session_create(%s)", (sha256(token),))
    return token


def as_cookie(token: str) -> dict[str, str]:
    return {"Cookie": f"{COOKIE}={token}"}


def new_session(tenants: Tenants, tenant: Tenant) -> bytes:
    return sha256(new_token(tenants, tenant))


def sha256(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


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


@pytest.fixture
def transaction(migrated_db: TestDatabase, tenants: Tenants) -> Iterator[psycopg.Connection]:
    """The owner on a new connection, in a transaction that is rolled back.

    After tenants, so it ends first: deleting them would wait for its locks.
    """
    with psycopg.connect(migrated_db.owner_url) as conn:
        yield conn
        conn.rollback()


@asynccontextmanager
async def running_app(
    app: FastAPI = main.app, *, raise_app_exceptions: bool = False
) -> AsyncGenerator[AsyncClient]:
    """A client for the app with its lifespan running; ASGITransport does not run it.

    An error in the app becomes the response a browser would get, unless
    raise_app_exceptions: then an error that leaves the app fails the request. https,
    because the client does not send Secure cookies over http.
    """
    transport = ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="https://test") as client,
    ):
        yield client


@pytest.fixture
async def client(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)
    monkeypatch.delenv("JOURNEY_COOKIE_SECURE", raising=False)
    async with running_app() as client:
        yield client


@dataclass(frozen=True)
class Session:
    """Requests with the cookie of one user."""

    client: AsyncClient
    headers: dict[str, str]

    async def send(self, method: str, path: str, body: object = None) -> Response:
        """The body is sent as JSON; bytes as they are, for JSON that cannot be written."""
        if body is None:
            return await self.client.request(method, path, headers=self.headers)
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers = {**self.headers, "Content-Type": "application/json"}
        return await self.client.request(method, path, content=content, headers=headers)


@pytest.fixture
def a(client: AsyncClient, tenants: Tenants) -> Session:
    return Session(client, as_cookie(new_token(tenants, tenants.a)))


@pytest.fixture
def b(client: AsyncClient, tenants: Tenants) -> Session:
    return Session(client, as_cookie(new_token(tenants, tenants.b)))


def assert_rejected(response: Response) -> None:
    """422 from the validation of the request, without the input."""
    assert response.status_code == 422, response.text
    for error in response.json()["detail"]:
        assert set(error) == {"type", "loc", "msg"}


def declared_models(operation: str, status: int) -> set[str]:
    """The names of the models that the OpenAPI schema gives for this response."""
    for path in main.app.openapi()["paths"].values():
        for candidate in path.values():
            if candidate["operationId"] == operation:
                response = candidate["responses"].get(str(status))
                if response is None:
                    return set()
                schema = response["content"]["application/json"]["schema"]
                return {s["$ref"].rsplit("/", 1)[1] for s in schema.get("anyOf", [schema])}
    raise AssertionError(f"no operation {operation}")


def declared_details(operation: str, status: int) -> set[str]:
    """The error codes that the OpenAPI schema gives for this response."""
    schemas = main.app.openapi()["components"]["schemas"]
    codes: set[str] = set()
    for model in declared_models(operation, status):
        detail = schemas[model]["properties"]["detail"]
        codes |= set(detail.get("enum", []))
        if "const" in detail:
            codes.add(detail["const"])
    return codes


class Logs:
    """What the app logged, formatted as in production."""

    def __init__(self) -> None:
        self.stream = io.StringIO()

    @property
    def text(self) -> str:
        return self.stream.getvalue()

    def lines(self) -> list[dict[str, Any]]:
        """Each line parsed; a line that is not JSON fails the test."""
        return [json.loads(line) for line in self.text.splitlines()]

    def requests(self) -> list[dict[str, Any]]:
        return [line for line in self.lines() if line["logger"] == "journey_api.request"]


@pytest.fixture
def logs() -> Iterator[Logs]:
    captured = Logs()
    handler = logging.StreamHandler(captured.stream)
    handler.setFormatter(JsonFormatter())
    # The test client's own lines; the API does not use httpx
    handler.addFilter(lambda record: record.name != "httpx")
    root = logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield captured
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
