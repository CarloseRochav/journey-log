"""Two transactions at the same time."""

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

import psycopg
import pytest

from conftest import Tenants
from metrics import query


def wait_until_blocked(superuser: psycopg.Connection, conn: psycopg.Connection) -> None:
    for _ in range(1000):
        (row,) = query(
            superuser, b"SELECT pg_blocking_pids(%s) <> '{}' AS blocked", conn.info.backend_pid
        )
        if row["blocked"]:
            return
        time.sleep(0.01)
    pytest.fail("The second transaction did not wait for the first")


def race(
    superuser: psycopg.Connection,
    tenants: Tenants,
    first: Callable[[psycopg.Connection], object],
    second: Callable[[psycopg.Connection], object],
) -> Future[object]:
    """The second starts while the first is uncommitted, and must wait for it."""
    with ThreadPoolExecutor() as pool, tenants.as_user(tenants.a) as two:
        with tenants.as_user(tenants.a) as one:
            first(one)
            future = pool.submit(second, two)
            wait_until_blocked(superuser, two)
        future.exception(timeout=30)
        return future
