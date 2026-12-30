"""A user with something in every table, made through app.* functions, for the export tests."""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from conftest import Tenant, Tenants
from metrics import WATER, archive, define, query

# More digits than a float holds
PRECISE = Decimal("1.123456789012345678901234567")
# Starts with a formula character; a text with a line break, quotes and a comma
FORMULA_TITLE = "=HYPERLINK(1)"
TRICKY_BODY = 'line one\nline "two", with a comma\r\nend'
# Metric keys that are also the names of daily.csv's fixed columns, in lowercase
FIXED_NAMES = ("date", "time", "title", "tags", "note")


@dataclass(frozen=True)
class Data:
    user: Tenant
    name: str
    day: date
    full: UUID  # the entry with every kind of value
    empty: UUID  # an entry without values or tags
    archived: UUID  # an archived metric with a value on full
    voided: UUID  # a voided lapse
    topic: UUID  # a root topic
    archived_topic: UUID  # an archived child of topic
    note: UUID  # a live note in topic, with every field
    archived_note: UUID  # a live note in archived_topic
    trashed_note: UUID  # a trashed note in topic


def with_values(payload: dict[str, object], values: dict[UUID, Decimal]) -> str:
    """An entry's payload. Decimals as JSON numbers, which Jsonb cannot write."""
    metrics = ", ".join(f'"{metric}": {value}' for metric, value in values.items())
    return f'{json.dumps(payload)[:-1]}, "metrics": {{{metrics}}}}}'


def new(conn: psycopg.Connection, statement: bytes, *args: object) -> UUID:
    (row,) = query(conn, statement, *args)
    return row["id"]


def fill(tenants: Tenants, user: Tenant, name: str, day: date) -> Data:
    with tenants.as_user(user) as conn:
        number = {**WATER, "kind": "number", "min": None, "max": None}
        precise = define(conn, **{**number, "key": "precise", "name": f"Precise {name}"})["id"]
        signed = define(conn, **{**number, "key": "signed", "name": "Signed"})["id"]
        zero = define(conn, **{**number, "key": "zero", "name": "Zero"})["id"]
        archived = define(conn, **{**number, "key": "old", "name": "Old"})["id"]
        fixed = [define(conn, **{**number, "key": key, "name": key})["id"] for key in FIXED_NAMES]

        texts = {"title": FORMULA_TITLE, "body": f"{TRICKY_BODY} {name}"}
        values = {precise: PRECISE, signed: Decimal(-3), zero: Decimal(0), archived: Decimal(7)}
        moment = {"entry_date": day.isoformat(), "entry_time": "21:40"}
        payload = with_values(
            {**moment, **texts, "tags": [f"tag {name}", "a, b"]},
            values | dict.fromkeys(fixed, Decimal(1)),
        )
        full = new(conn, b"SELECT * FROM app.entry_create(%s::jsonb)", payload)
        later = {"entry_date": (day + timedelta(days=1)).isoformat()}
        empty = new(conn, b"SELECT * FROM app.entry_create(%s)", Jsonb(later))
        assert archive(conn, archived, True) != []

        kpi = {
            "metric_id": str(precise),
            "period": "week",
            "agg": "sum",
            "target": 5,
            "direction": "higher_is_better",
        }
        query(conn, b"SELECT * FROM app.kpi_create(%s)", Jsonb(kpi))
        tracker = Jsonb({"name": f"Tracker {name}", "started_on": day.isoformat()})
        tracker_id = new(conn, b"SELECT * FROM app.tracker_create(%s)", tracker)
        lapse = Jsonb({"lapse_on": day.isoformat(), "lapse_time": "21:40", "note": f"Lapse {name}"})
        new(conn, b"SELECT * FROM app.lapse_create(%s, %s)", tracker_id, lapse)
        voided = new(conn, b"SELECT * FROM app.lapse_create(%s, %s)", tracker_id, lapse)
        query(conn, b"SELECT * FROM app.lapse_void(%s, %s)", voided, f"Reason {name}")

        topic_payload = Jsonb({"title": f"Topic {name}"})
        topic = new(conn, b"SELECT * FROM app.study_topic_create(%s)", topic_payload)
        child = Jsonb({"title": f"Subtopic {name}", "parent_id": str(topic)})
        archived_topic = new(conn, b"SELECT * FROM app.study_topic_create(%s)", child)
        save = b"SELECT * FROM app.study_note_save(%s)"
        note_payload = {
            "topic_id": str(topic),
            "note_date": day.isoformat(),
            "title": f"Note {name}",
            "body": f"{TRICKY_BODY} note {name}",
            "source_label": f"Source {name}",
            "source_url": "https://example.com/notes",
            "minutes": 25,
        }
        note = new(conn, save, Jsonb(note_payload))
        in_archived = {"topic_id": str(archived_topic), "body": f"Archived note {name}"}
        archived_note = new(conn, save, Jsonb(in_archived))
        trashed = {"topic_id": str(topic), "body": f"Trashed note {name}"}
        trashed_note = new(conn, save, Jsonb(trashed))
        new(conn, b"SELECT * FROM app.study_note_trash(%s)", trashed_note)
        query(conn, b"SELECT * FROM app.study_topic_archive(%s)", archived_topic)
    return Data(
        user,
        name,
        day,
        full,
        empty,
        archived,
        voided,
        topic,
        archived_topic,
        note,
        archived_note,
        trashed_note,
    )


def revise(superuser: psycopg.Connection, user: Tenant, entry: UUID, name: str) -> None:
    """A revision of an entry of any date: app.entry_update changes only one of today."""
    changes = {"title": {"from": f"Old title {name}", "to": f"Title {name}"}}
    superuser.execute(
        "INSERT INTO app.entry_revisions (user_id, entry_id, changes) VALUES (%s, %s, %s)",
        (user.id, entry, Jsonb(changes)),
    )


def export_text(tenants: Tenants, user: Tenant) -> str:
    with tenants.as_user(user) as conn:
        row = conn.execute("SELECT app.export_user_data()::text").fetchone()
    assert row is not None
    return row[0]


def parse(text: str) -> dict[str, object]:
    return json.loads(text, parse_float=Decimal)
