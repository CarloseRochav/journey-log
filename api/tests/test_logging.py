"""Structured logs: one JSON line per request, and nothing of the journal in any line."""

import asyncio
import json
import logging
import os
import re
import socket
import subprocess
import sys
import time
import traceback
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast
from uuid import uuid4

import httpx
import psycopg
import pytest
from httpx import AsyncClient
from psycopg import AsyncConnection, sql
from psycopg.conninfo import make_conninfo
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from conftest import (
    COOKIE,
    Logs,
    Session,
    Tenants,
    TestDatabase,
    create_user,
    running_app,
)
from journey_api.auth.passwords import hash_password
from journey_api.db import Pool
from journey_api.entries import service as entries_service
from journey_api.entries.schemas import EntryIn, EntryOut
from journey_api.health.service import database_is_healthy
from journey_api.request_log import RequestLogMiddleware

API_DIR = Path(__file__).resolve().parents[1]
REQUEST_FIELDS = {"time", "level", "logger", "message", "request_id", "method", "route"} | {
    "status",
    "duration_ms",
    "user_id",
}
HEX_ID = re.compile(r"[0-9a-f]{32}")


def plant() -> str:
    """Text that must appear in no log line."""
    return f"plant{uuid4().hex}"


def only_request(logs: Logs) -> dict[str, object]:
    (line,) = logs.requests()
    return line


# What is never logged


async def test_a_body_and_a_query_are_not_logged(a: Session, logs: Logs) -> None:
    secret = plant()

    created = await a.send("POST", "/api/entries", {"entry_date": "2026-01-02", "body": secret})
    listed = await a.send("GET", f"/api/entries?tag={secret}&{secret}={secret}")

    assert (created.status_code, listed.status_code) == (201, 200)
    assert secret not in logs.text
    assert [line["route"] for line in logs.requests()] == ["/api/entries", "/api/entries"]


async def test_a_cookie_is_not_logged(client: AsyncClient, logs: Logs) -> None:
    secret = plant()

    response = await client.get("/api/auth/me", headers={"Cookie": f"{COOKIE}={secret}"})

    assert response.status_code == 401
    assert secret not in logs.text
    assert only_request(logs)["user_id"] is None


async def test_emails_of_a_failed_and_a_locked_login_are_not_logged(
    client: AsyncClient, logs: Logs
) -> None:
    email = f"{plant()}@example.com"

    for _ in range(6):
        response = await client.post(
            "/api/auth/login", json={"email": email, "password": "not the password"}
        )
        assert response.status_code == 401

    assert email.split("@")[0] not in logs.text
    events = [line for line in logs.lines() if line.get("event") == "login_locked"]
    assert len(events) == 1
    assert set(events[0]) == {"time", "level", "logger", "message", "request_id", "event"}
    assert [line["status"] for line in logs.requests()] == [401] * 6


async def test_the_text_and_detail_of_an_sql_error_are_not_logged(
    a: Session, logs: Logs, monkeypatch: pytest.MonkeyPatch
) -> None:
    message, detail, body = plant(), plant(), plant()

    async def failing_create(conn: AsyncConnection, entry: EntryIn) -> EntryOut:
        raise_it = sql.SQL(
            "DO $$ BEGIN RAISE EXCEPTION USING MESSAGE = {}, DETAIL = {}, ERRCODE = '23505'; END $$"
        ).format(sql.Literal(message), sql.Literal(detail))
        await conn.execute(raise_it)
        raise AssertionError("unreachable")

    monkeypatch.setattr(entries_service, "create", failing_create)

    response = await a.send("POST", "/api/entries", {"entry_date": "2026-01-02", "body": body})

    assert response.status_code == 500
    for secret in (message, detail, body):
        assert secret not in logs.text
    line = only_request(logs)
    assert (line["level"], line["status"], line["route"]) == ("ERROR", 500, "/api/entries")
    exception = cast(dict[str, object], line["exception"])
    assert exception["type"] == "psycopg.errors.UniqueViolation"
    assert exception["sqlstate"] == "23505"
    assert exception["frames"]


def test_an_exception_a_library_logs_is_reduced_to_type_sqlstate_and_frames(logs: Logs) -> None:
    secret, cause_secret = plant(), plant()
    library = logging.getLogger("some.library")

    try:
        try:
            raise psycopg.errors.UniqueViolation(cause_secret)
        except psycopg.Error as cause:
            raise ValueError(secret) from cause
    except ValueError as error:
        library.exception("failed")
        library.warning("failed: %s, %r", error, error)
        library.warning("failed: %(error)s", {"error": error})

    assert secret not in logs.text
    assert cause_secret not in logs.text
    logged, as_arg, as_mapping = logs.lines()
    exception = logged["exception"]
    assert exception["type"] == "builtins.ValueError"
    assert exception["sqlstate"] is None
    assert exception["frames"][0]["function"] == (
        "test_an_exception_a_library_logs_is_reduced_to_type_sqlstate_and_frames"
    )
    assert set(exception["frames"][0]) == {"file", "line", "function"}
    assert exception["cause"]["type"] == "psycopg.errors.UniqueViolation"
    assert as_arg["message"] == "failed: builtins.ValueError, 'builtins.ValueError'"
    assert as_mapping["message"] == "failed: builtins.ValueError"


def test_an_exception_s_implicit_context_is_described(logs: Logs) -> None:
    secret = plant()
    try:
        try:
            raise KeyError(secret)
        except KeyError:
            raise RuntimeError(secret)  # noqa: B904  # the implicit context is the point
    except RuntimeError:
        logging.getLogger("some.library").exception("failed")

    assert secret not in logs.text
    (line,) = logs.lines()
    assert line["exception"]["cause"]["type"] == "builtins.KeyError"


# The request line


async def test_one_line_per_request_with_the_session_s_user(
    a: Session, tenants: Tenants, logs: Logs
) -> None:
    response = await a.send("GET", "/api/auth/me")

    line = only_request(logs)
    assert set(line) == REQUEST_FIELDS
    assert line["message"] == "request"
    assert line["level"] == "INFO"
    assert (line["method"], line["route"], line["status"]) == ("GET", "/api/auth/me", 200)
    assert line["user_id"] == str(tenants.a.id)
    assert line["request_id"] == response.headers["x-request-id"]
    assert isinstance(line["duration_ms"], float)


async def test_the_route_is_the_template(a: Session, logs: Logs) -> None:
    entry_id = uuid4()

    response = await a.send("GET", f"/api/entries/{entry_id}")

    assert response.status_code == 404
    assert only_request(logs)["route"] == "/api/entries/{entry_id}"
    assert str(entry_id) not in logs.text


async def test_a_login_names_its_user(
    client: AsyncClient, owner: psycopg.Connection, logs: Logs
) -> None:

    email = f"login-{uuid4()}@example.com"
    tenant = create_user(owner, email, hash_password("Correct hörse battery"))
    try:
        response = await client.post(
            "/api/auth/login", json={"email": email, "password": "Correct hörse battery"}
        )
    finally:
        owner.execute("DELETE FROM app.users WHERE id = %s", (tenant.id,))

    assert response.status_code == 200
    line = only_request(logs)
    assert (line["route"], line["user_id"]) == ("/api/auth/login", str(tenant.id))
    assert email not in logs.text


async def test_an_unmatched_path_is_not_logged(client: AsyncClient, logs: Logs) -> None:
    secret = plant()

    response = await client.get(f"/api/{secret}/x?{secret}=1")

    assert response.status_code == 404
    assert secret not in logs.text
    line = only_request(logs)
    assert (line["route"], line["status"]) == (None, 404)


async def test_a_successful_health_check_writes_no_line(client: AsyncClient, logs: Logs) -> None:
    assert (await client.get("/api/health")).status_code == 200

    assert logs.lines() == []


async def test_a_failed_health_check_writes_its_line(
    migrated_db: TestDatabase, monkeypatch: pytest.MonkeyPatch, logs: Logs
) -> None:
    # Port 1 refuses connections, so the check runs out of time
    monkeypatch.setenv("JOURNEY_DATABASE_URL", make_conninfo(migrated_db.api_url, port=1))
    async with running_app() as client:
        response = await client.get("/api/health")

    assert response.status_code == 503
    request_id = response.headers["x-request-id"]
    lines = [line for line in logs.lines() if line.get("request_id") == request_id]
    assert [line.get("event") for line in lines] == ["health_check_timeout", None]
    assert (lines[1]["route"], lines[1]["status"]) == ("/api/health", 503)


class _FailingPool:
    @asynccontextmanager
    async def connection(self) -> AsyncGenerator[None]:
        raise psycopg.OperationalError(SECRET_OF_THE_POOL)
        yield


SECRET_OF_THE_POOL = plant()


async def test_a_health_check_error_is_logged_without_its_text(logs: Logs) -> None:
    assert not await database_is_healthy(cast(Pool, _FailingPool()))

    assert SECRET_OF_THE_POOL not in logs.text
    (line,) = logs.lines()
    assert (line["event"], line["exception"]["type"]) == (
        "health_check_failed",
        "psycopg.OperationalError",
    )


# The request ID


async def test_a_valid_request_id_is_kept(client: AsyncClient, logs: Logs) -> None:
    request_id = uuid4().hex

    response = await client.get("/api/auth/me", headers={"X-Request-ID": request_id})

    assert response.headers["x-request-id"] == request_id
    assert only_request(logs)["request_id"] == request_id


@pytest.mark.parametrize(
    "sent",
    [
        None,
        "",
        uuid4().hex + "0",  # 33 characters
        uuid4().hex[:31],
        uuid4().hex.upper(),
        str(uuid4()),  # with dashes
        "g" * 32,
    ],
)
async def test_another_request_id_is_replaced(
    client: AsyncClient, logs: Logs, sent: str | None
) -> None:
    headers = {} if sent is None else {"X-Request-ID": sent}

    response = await client.get("/api/auth/me", headers=headers)

    request_id = response.headers["x-request-id"]
    assert HEX_ID.fullmatch(request_id)
    assert request_id != sent
    line = only_request(logs)
    assert line["request_id"] == request_id
    if sent:
        assert sent.strip() not in logs.text


async def test_each_request_gets_its_own_id(client: AsyncClient) -> None:
    first = await client.get("/api/auth/me")
    second = await client.get("/api/auth/me")

    assert first.headers["x-request-id"] != second.headers["x-request-id"]


# uvicorn with the production log configuration


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_uvicorn_writes_json_lines_and_no_access_log(migrated_db: TestDatabase) -> None:
    secret = plant()
    port = _free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "journey_api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-config",
            "src/journey_api/log_config.json",
            "--no-access-log",
        ],
        cwd=API_DIR,
        env={**os.environ, "JOURNEY_DATABASE_URL": migrated_db.api_url},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 20
        while True:
            try:
                if httpx.get(f"{base}/api/health", timeout=2).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            assert time.monotonic() < deadline, "uvicorn did not start"
            time.sleep(0.1)
        assert httpx.get(f"{base}/api/health?q={secret}").status_code == 200
        assert httpx.get(f"{base}/api/{secret}?q={secret}").status_code == 404
    finally:
        process.terminate()
        stdout, stderr = process.communicate(timeout=20)

    assert secret not in stdout + stderr
    lines = [json.loads(line) for line in (stdout + stderr).splitlines()]
    loggers = {line["logger"] for line in lines}
    assert "uvicorn.error" in loggers
    assert "uvicorn.access" not in loggers
    (request,) = [line for line in lines if line["logger"] == "journey_api.request"]
    assert (request["route"], request["status"]) == (None, 404)


# What a library formats itself


def test_an_exception_as_the_message_is_reduced_to_its_type(logs: Logs) -> None:
    secret = plant()

    logging.getLogger("uvicorn.error").error(OSError(secret))

    assert secret not in logs.text
    assert logs.lines()[0]["message"] == "builtins.OSError"


def test_a_formatted_traceback_is_omitted(logs: Logs) -> None:
    secret = plant()
    try:
        raise RuntimeError(secret)
    except RuntimeError:
        text = traceback.format_exc()
    library = logging.getLogger("uvicorn.error")

    # As uvicorn logs a failed lifespan
    library.error(text)
    library.error("failed:\n%s", text)

    assert secret not in logs.text
    assert [line["message"] for line in logs.lines()] == ["traceback_omitted"] * 2


# The middleware around an app that fails late or is cancelled


async def _call(app: ASGIApp) -> list[Message]:
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {"type": "http", "method": "GET", "path": "/x", "headers": []}
    await RequestLogMiddleware(app)(scope, receive, send)
    return sent


async def test_an_error_after_the_response_started_keeps_its_status(logs: Logs) -> None:
    secret = plant()

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError(secret)

    with pytest.raises(RuntimeError):
        await _call(app)

    assert secret not in logs.text
    line = only_request(logs)
    assert (line["status"], line["level"]) == (200, "ERROR")


async def test_a_cancelled_request_writes_its_line(logs: Logs) -> None:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _call(app)

    line = only_request(logs)
    assert (line["status"], line["level"], line["route"]) == (499, "INFO", None)
