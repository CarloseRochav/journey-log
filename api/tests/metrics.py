"""Metric functions as calls, and what the tests of metrics and entries share."""

from uuid import UUID

import psycopg
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb

WATER: dict[str, object] = {
    "key": "water",
    "name": "Water",
    "unit": "glasses",
    "kind": "integer",
    "min": 0,
    "max": 20,
    "default_agg": "sum",
}


def query(conn: psycopg.Connection, statement: bytes, *args: object) -> list[DictRow]:
    with conn.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(statement, args).fetchall()


def define(conn: psycopg.Connection, **changes: object) -> DictRow:
    (row,) = query(conn, b"SELECT * FROM app.metric_define(%s)", Jsonb({**WATER, **changes}))
    return row


def update(conn: psycopg.Connection, metric: UUID, **payload: object) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.metric_update(%s, %s)", metric, Jsonb(payload))


def archive(conn: psycopg.Connection, metric: UUID, archived: bool) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.metric_archive(%s, %s)", metric, archived)


def set_user(conn: psycopg.Connection, user: UUID) -> None:
    conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user),))


def on(table: str, statement: str) -> bytes:
    return statement.replace("__table__", table).encode()
