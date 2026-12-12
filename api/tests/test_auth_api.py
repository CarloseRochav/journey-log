import re
from collections.abc import Iterator
from http.cookies import Morsel, SimpleCookie
from uuid import uuid4

import psycopg
import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from httpx import AsyncClient, Response

from conftest import (
    COOKIE,
    Session,
    Tenant,
    Tenants,
    TestDatabase,
    as_cookie,
    create_user,
    new_token,
    running_app,
    session_user,
    sha256,
)
from journey_api.auth import service
from journey_api.auth.passwords import PASSWORD_MAX_LENGTH, hash_password
from journey_api.auth.schemas import EMAIL_MAX_LENGTH
from journey_api.main import app

PASSWORD = "Correct hörse battery"
INVALID = {"detail": "invalid_credentials"}
NOT_AUTHENTICATED = {"detail": "not_authenticated"}
PUBLIC = {"get_health", "login"}


@pytest.fixture(scope="module")
def stored_hash() -> str:
    return hash_password(PASSWORD)


@pytest.fixture
def user(owner: psycopg.Connection, stored_hash: str) -> Iterator[Tenant]:
    email = f"login-{uuid4()}@example.com"
    user = create_user(owner, email, stored_hash, "America/Mexico_City")
    yield user
    owner.execute("DELETE FROM app.users WHERE id = %s", (user.id,))


async def log_in(client: AsyncClient, email: str, password: str = PASSWORD) -> Response:
    # The same request ID each time, so that responses can be compared header by header
    return await client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-Request-ID": "0" * 32},
    )


def session_cookie(response: Response) -> Morsel[str]:
    cookies = SimpleCookie(response.headers["set-cookie"])
    assert list(cookies) == [COOKIE]
    return cookies[COOKIE]


def count_sessions(owner: psycopg.Connection, user: Tenant) -> int:
    row = owner.execute(
        "SELECT count(*) FROM app.sessions WHERE user_id = %s", (user.id,)
    ).fetchone()
    assert row is not None
    return row[0]


async def test_login_me_and_logout(client: AsyncClient, user: Tenant) -> None:
    body = {"id": str(user.id), "email": user.email, "timezone": "America/Mexico_City"}

    response = await log_in(client, user.email)
    assert response.status_code == 200
    assert response.json() == body
    token = session_cookie(response).value

    response = await client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json() == body

    response = await client.post("/api/auth/logout")
    assert response.status_code == 204
    assert response.content == b""

    # The browser has dropped the cookie, and the server no longer accepts it
    assert COOKIE not in client.cookies
    response = await client.get("/api/auth/me", headers=as_cookie(token))
    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


async def test_me_answers_with_the_users_id(a: Session, b: Session, tenants: Tenants) -> None:
    # The web app keys its drafts by this id (spec 09): each user gets their own
    for session, tenant in ((a, tenants.a), (b, tenants.b)):
        response = await session.send("GET", "/api/auth/me")
        assert response.status_code == 200
        assert response.json()["id"] == str(tenant.id)
    assert tenants.a.id != tenants.b.id


async def test_logout_ends_only_that_session(client: AsyncClient, user: Tenant) -> None:
    first = session_cookie(await log_in(client, user.email)).value
    second = session_cookie(await log_in(client, user.email)).value
    client.cookies.clear()
    assert first != second

    await client.post("/api/auth/logout", headers=as_cookie(first))

    assert (await client.get("/api/auth/me", headers=as_cookie(first))).status_code == 401
    assert (await client.get("/api/auth/me", headers=as_cookie(second))).status_code == 200


async def test_login_accepts_any_letter_case(client: AsyncClient, user: Tenant) -> None:
    response = await log_in(client, user.email.upper())

    assert response.status_code == 200
    assert response.json()["email"] == user.email


async def test_me_is_the_user_of_the_session(client: AsyncClient, tenants: Tenants) -> None:
    for tenant in (tenants.a, tenants.b):
        response = await client.get("/api/auth/me", headers=as_cookie(new_token(tenants, tenant)))
        assert response.json()["email"] == tenant.email


async def test_wrong_password_and_unknown_email_look_the_same(
    client: AsyncClient,
    owner: psycopg.Connection,
    user: Tenant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    verified: list[str] = []
    verify = service.verify_password

    def spy(password: str, password_hash: str) -> bool:
        verified.append(password_hash)
        return verify(password, password_hash)

    monkeypatch.setattr(service, "verify_password", spy)

    wrong = await log_in(client, user.email, "not the password")
    unknown = await log_in(client, f"nobody-{uuid4()}@example.com")

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == INVALID
    assert dict(wrong.headers) == dict(unknown.headers)
    assert "set-cookie" not in wrong.headers
    assert count_sessions(owner, user) == 0
    # Both take the time of one verification, with the same parameters
    assert len(verified) == 2
    parameters = [re.sub(r"\$[^$]+\$[^$]+$", "", password_hash) for password_hash in verified]
    assert parameters[0] == parameters[1]


async def test_password_of_the_dummy_hash_logs_nobody_in(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def accept(password: str, password_hash: str) -> bool:
        return True

    monkeypatch.setattr(service, "verify_password", accept)

    response = await log_in(client, f"nobody-{uuid4()}@example.com")

    assert response.status_code == 401
    assert response.json() == INVALID


@pytest.mark.parametrize(
    "body",
    [
        rb'{"email": "a@example.com\u0000", "password": "marker"}',
        rb'{"email": "a@example.com", "password": "marker\u0000"}',
        # Half a surrogate pair, which UTF-8 cannot hold
        rb'{"email": "a@example.com\ud800", "password": "marker"}',
        rb'{"email": "a@example.com", "password": "marker\ud800"}',
        b'{"email": "%s", "password": "marker"}' % (b"a" * (EMAIL_MAX_LENGTH + 1)),
        b'{"email": "a@example.com", "password": "marker%s"}' % (b"a" * PASSWORD_MAX_LENGTH),
        b'{"email": "a@example.com", "password": ["marker"]}',
        b'{"password": "marker"}',
        b'"marker"',
        b'{"marker',
    ],
)
async def test_unusable_input_is_422_and_not_echoed(client: AsyncClient, body: bytes) -> None:
    response = await client.post(
        "/api/auth/login", content=body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert "marker" not in response.text
    for error in response.json()["detail"]:
        assert set(error) == {"type", "loc", "msg"}


async def test_longest_input_is_accepted(client: AsyncClient) -> None:
    response = await log_in(client, "a" * EMAIL_MAX_LENGTH, "a" * PASSWORD_MAX_LENGTH)

    assert response.status_code == 401


async def test_cookie_attributes(
    client: AsyncClient, owner: psycopg.Connection, user: Tenant
) -> None:
    cookie = session_cookie(await log_in(client, user.email))

    assert cookie["httponly"] is True
    assert cookie["secure"] is True
    assert cookie["samesite"].lower() == "lax"
    assert cookie["path"] == "/"
    assert cookie["max-age"] == str(400 * 24 * 60 * 60)
    assert cookie["domain"] == ""
    # 32 random bytes, of which the database has only the hash
    assert len(cookie.value) == 43
    row = owner.execute(
        "SELECT token_hash FROM app.sessions WHERE user_id = %s", (user.id,)
    ).fetchone()
    assert row == (sha256(cookie.value),)


async def test_logout_removes_the_cookie_with_the_same_attributes(
    client: AsyncClient, user: Tenant
) -> None:
    await log_in(client, user.email)

    cookie = session_cookie(await client.post("/api/auth/logout"))

    assert cookie.value == ""
    assert cookie["max-age"] == "0"
    assert cookie["path"] == "/"
    assert cookie["secure"] is True
    assert cookie["httponly"] is True
    assert cookie["samesite"].lower() == "lax"


async def test_secure_can_be_turned_off(
    migrated_db: TestDatabase, user: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JOURNEY_DATABASE_URL", migrated_db.api_url)
    monkeypatch.setenv("JOURNEY_COOKIE_SECURE", "false")

    async with running_app() as client:
        cookie = session_cookie(await log_in(client, user.email))

    assert cookie["secure"] == ""
    assert cookie["httponly"] is True


async def test_every_other_route_needs_a_session(
    client: AsyncClient, owner: psycopg.Connection, tenants: Tenants
) -> None:
    expired = new_token(tenants, tenants.a)
    owner.execute(
        "UPDATE app.sessions SET expires_at = now() - interval '1 second' WHERE token_hash = %s",
        (sha256(expired),),
    )
    attempts: list[dict[str, str]] = [{}, as_cookie(""), as_cookie("unknown"), as_cookie(expired)]
    walked: set[str] = set()

    # Not app.routes: it does not show the routes of included routers
    for route in iter_route_contexts(app.routes):
        if not isinstance(route.original_route, APIRoute):
            # FastAPI's own documentation pages, which hold no data
            assert route.path in {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
            continue
        assert route.name is not None
        assert route.path is not None
        walked.add(route.name)
        if route.name in PUBLIC:
            continue
        for method in route.methods or set():
            for headers in attempts:
                path = re.sub(r"\{[^}]+\}", str(uuid4()), route.path)
                response = await client.request(method, path, headers=headers)
                assert (response.status_code, response.json()) == (401, NOT_AUTHENTICATED), (
                    f"{method} {path} with {headers}"
                )

    assert walked >= PUBLIC | {
        "get_me",
        "logout",
        "list_metrics",
        "define_metric",
        "update_metric",
        "archive_metric",
        "list_entries",
        "create_entry",
        "get_entry",
        "update_entry",
        "delete_entry",
        "log_entry",
        "list_tags",
    }
    # An unknown token is not a session, and the walk ended nobody's
    assert session_user(owner, sha256("unknown")) is None


async def test_responses_are_declared(client: AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    operations = {
        "login": paths["/api/auth/login"]["post"],
        "logout": paths["/api/auth/logout"]["post"],
        "get_me": paths["/api/auth/me"]["get"],
    }

    for name, operation in operations.items():
        assert operation["operationId"] == name
        schema = operation["responses"]["401"]["content"]["application/json"]["schema"]
        model = "InvalidCredentials" if name == "login" else "NotAuthenticated"
        assert schema == {"$ref": f"#/components/schemas/{model}"}
        assert ("security" in operation) == (name != "login")
        # The cookie is not an argument of the generated client
        assert "parameters" not in operation
    assert set(operations["logout"]["responses"]) == {"204", "401"}
