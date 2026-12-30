"""Every function in schema app has a cross-tenant case, or an exemption with its reason.

A case calls its function as user b, with what belongs to user a. The list is written out, and
compared with the database: pytest collects before migrated_db builds it.
"""

import re
import secrets
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import cast
from uuid import UUID

import psycopg
import pytest
from psycopg import sql
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

import catalog
from conftest import Tenant, Tenants, TestDatabase, new_session, sha256
from exports import revise
from metrics import WATER, query, set_user

DAY_A = date(2026, 3, 1)
# Today: an entry can be changed only on its own date
DAY_B = datetime.now(UTC).date()


@dataclass(frozen=True)
class Rows:
    """What one user has. The names of a and b differ, so that b can ask for those of a."""

    user: Tenant
    day: date
    name: str
    key: str
    token_hash: bytes
    metric: UUID
    entry: UUID
    kpi: UUID
    tracker: UUID
    lapse: UUID
    voided: UUID
    topic: UUID
    archived_topic: UUID
    empty_topic: UUID
    note: UUID
    note_updated_at: datetime
    trashed_note: UUID


@dataclass(frozen=True)
class World:
    db: TestDatabase
    superuser: psycopg.Connection
    a: Rows
    b: Rows


# --- What a case expects ---


@dataclass(frozen=True)
class Refused:
    """The call fails with this SQLSTATE, and this message if it is an error of the app."""

    sqlstate: str
    message: str | None = None


NO_ROW = "no row"
FALSE = "false"
# For a function that is not given an ID of a: it works, and answers with nothing of a
OWN = "own rows"

UNKNOWN_METRIC = Refused("JL422", "unknown_metric")
UNKNOWN_TOPIC = Refused("JL422", "unknown_topic")
NOT_REFERENCED = Refused(ForeignKeyViolation.sqlstate or "")
NOT_UNIQUE = Refused(UniqueViolation.sqlstate or "")
# A create with the client id of a row of a
ID_TAKEN = Refused("JL409", "id_taken")


@dataclass(frozen=True)
class Case:
    args: Callable[[World], list[object]]
    expected: Refused | str


def case(expected: Refused | str, args: Callable[[World], list[object]]) -> Case:
    return Case(args, expected)


def new_metric(w: World) -> Jsonb:
    return Jsonb({**WATER, "key": w.a.key, "name": "Taken"})


def new_tracker(w: World, **changes: object) -> Jsonb:
    return Jsonb({"name": "Taken", "started_on": DAY_B.isoformat(), **changes})


def new_kpi(metric: UUID) -> dict[str, object]:
    return {
        "metric_id": str(metric),
        "period": "week",
        "agg": "sum",
        "target": 5,
        "direction": "higher_is_better",
    }


def new_entry(day: date, **changes: object) -> Jsonb:
    return Jsonb({"entry_date": day.isoformat(), **changes})


def note_update(note: UUID, updated_at: datetime, topic: UUID) -> Jsonb:
    """An update with the right updated_at: only the owner of the note may stop it."""
    payload = {"id": str(note), "updated_at": updated_at.isoformat(), "topic_id": str(topic)}
    return Jsonb({**payload, "body": "Taken"})


def new_lapse(lapse: UUID) -> Jsonb:
    """On a day of b's tracker, with the id of a lapse of a."""
    return Jsonb({"id": str(lapse), "lapse_on": DAY_B.isoformat(), "note": "Taken"})


def new_note(w: World, note: UUID) -> Jsonb:
    """In a topic of b, with the id of a note of a as the create's id."""
    return Jsonb({"new_id": str(note), "topic_id": str(w.b.topic), "body": "Taken"})


TAKEN = Jsonb({"name": "Taken"})
TAKEN_TITLE = Jsonb({"title": "Taken"})

# Every call would do something if a row of a could be reached
CASES: dict[str, list[Case]] = {
    "app.abstinence_runs(uuid)": [case(NO_ROW, lambda w: [w.a.tracker])],
    "app.abstinence_status(uuid)": [case(NO_ROW, lambda w: [w.a.tracker])],
    "app.entries_list(date,date,text,jsonb,integer)": [
        case(OWN, lambda w: [None, None, None, None, None]),
        case(NO_ROW, lambda w: [DAY_A, DAY_A, None, None, None]),
        case(NO_ROW, lambda w: [None, None, w.a.name, None, None]),
    ],
    "app.entry_create(jsonb)": [
        case(OWN, lambda w: [new_entry(DAY_A, title="Taken", tags=[w.a.name])]),
        case(ID_TAKEN, lambda w: [new_entry(DAY_A, id=str(w.a.entry))]),
        case(UNKNOWN_METRIC, lambda w: [new_entry(DAY_A, metrics={str(w.a.metric): 1})]),
    ],
    "app.entry_delete(uuid)": [case(FALSE, lambda w: [w.a.entry])],
    "app.entry_get(uuid)": [case(NO_ROW, lambda w: [w.a.entry])],
    "app.entry_log(jsonb)": [
        case(OWN, lambda w: [new_entry(DAY_A, metrics={str(w.b.metric): 1})]),
        case(UNKNOWN_METRIC, lambda w: [new_entry(DAY_B, metrics={str(w.a.metric): 1})]),
    ],
    "app.entry_log_get(date)": [case(NO_ROW, lambda w: [DAY_A])],
    "app.entry_metrics_set(uuid,jsonb)": [
        case(NO_ROW, lambda w: [w.a.entry, Jsonb({str(w.a.metric): 1})]),
        case(NO_ROW, lambda w: [w.a.entry, Jsonb({str(w.a.metric): None})]),
        case(UNKNOWN_METRIC, lambda w: [w.b.entry, Jsonb({str(w.a.metric): 1})]),
    ],
    "app.entry_revision_add(uuid,jsonb)": [
        case(FALSE, lambda w: [w.a.entry, Jsonb({})]),
        case(OWN, lambda w: [w.b.entry, Jsonb({})]),
    ],
    "app.entry_revisions_list(uuid)": [case(NO_ROW, lambda w: [w.a.entry])],
    "app.entry_tags_set(uuid,jsonb)": [
        case(NOT_REFERENCED, lambda w: [w.a.entry, Jsonb(["taken"])]),
        # Nothing to refuse, but the links of a must stay
        case(OWN, lambda w: [w.a.entry, Jsonb([])]),
        case(OWN, lambda w: [w.b.entry, Jsonb([w.a.name])]),
    ],
    "app.entry_update(uuid,jsonb)": [
        case(NO_ROW, lambda w: [w.a.entry, new_entry(DAY_A, title="Taken")]),
        case(OWN, lambda w: [w.b.entry, new_entry(DAY_B, tags=[w.a.name])]),
        case(
            UNKNOWN_METRIC,
            lambda w: [w.b.entry, new_entry(DAY_B, metrics={str(w.a.metric): 1})],
        ),
    ],
    "app.export_user_data()": [case(OWN, lambda w: [])],
    "app.kpi_create(jsonb)": [
        case(UNKNOWN_METRIC, lambda w: [Jsonb(new_kpi(w.a.metric))]),
        case(ID_TAKEN, lambda w: [Jsonb({**new_kpi(w.b.metric), "id": str(w.a.kpi)})]),
    ],
    "app.kpi_delete(uuid)": [case(FALSE, lambda w: [w.a.kpi])],
    "app.kpi_status(uuid,date)": [case(NO_ROW, lambda w: [w.a.kpi, DAY_A])],
    "app.kpi_update(uuid,jsonb)": [case(NO_ROW, lambda w: [w.a.kpi, TAKEN])],
    "app.kpis_list()": [case(OWN, lambda w: [])],
    "app.lapse_check(uuid,date,time without time zone)": [
        case(FALSE, lambda w: [w.a.tracker, DAY_A, None])
    ],
    "app.lapse_create(uuid,jsonb)": [
        case(NO_ROW, lambda w: [w.a.tracker, Jsonb({"lapse_on": DAY_A.isoformat()})]),
        case(ID_TAKEN, lambda w: [w.b.tracker, new_lapse(w.a.lapse)]),
        case(ID_TAKEN, lambda w: [w.b.tracker, new_lapse(w.a.voided)]),
    ],
    "app.lapse_undo(uuid)": [case(FALSE, lambda w: [w.a.lapse])],
    "app.lapse_unvoid(uuid)": [case(NO_ROW, lambda w: [w.a.voided])],
    "app.lapse_update(uuid,jsonb)": [
        case(NO_ROW, lambda w: [w.a.lapse, Jsonb({"note": "Taken"})]),
        case(NO_ROW, lambda w: [w.a.lapse, Jsonb({"lapse_on": DAY_B.isoformat()})]),
    ],
    "app.lapse_void(uuid,text)": [case(NO_ROW, lambda w: [w.a.lapse, "Taken"])],
    "app.lapses_list(uuid,boolean)": [
        case(NO_ROW, lambda w: [w.a.tracker, False]),
        case(NO_ROW, lambda w: [w.a.tracker, True]),
    ],
    "app.metric_archive(uuid,boolean)": [case(NO_ROW, lambda w: [w.a.metric, True])],
    "app.metric_define(jsonb)": [
        case(OWN, lambda w: [new_metric(w)]),
        case(ID_TAKEN, lambda w: [Jsonb({**WATER, "id": str(w.a.metric)})]),
    ],
    "app.metric_series(uuid,text,date,date,text)": [
        case(NO_ROW, lambda w: [w.a.metric, "day", DAY_A, DAY_A, None])
    ],
    "app.metric_streak(uuid,numeric)": [case(NO_ROW, lambda w: [w.a.metric, None])],
    "app.metric_summary(uuid,date,date)": [case(NO_ROW, lambda w: [w.a.metric, DAY_A, DAY_A])],
    "app.metric_update(uuid,jsonb)": [
        case(NO_ROW, lambda w: [w.a.metric, TAKEN]),
        # Refused if the value of a were found
        case(NO_ROW, lambda w: [w.a.metric, Jsonb({"max": 1})]),
    ],
    "app.metric_upsert(jsonb)": [case(OWN, lambda w: [new_metric(w)])],
    "app.metrics_list(boolean)": [case(OWN, lambda w: [True])],
    "app.metrics_seed()": [case(OWN, lambda w: [])],
    "app.period_compare(uuid,text,date,text)": [
        case(NO_ROW, lambda w: [w.a.metric, "week", DAY_A, None])
    ],
    "app.session_create(bytea)": [
        case(NOT_UNIQUE, lambda w: [w.a.token_hash]),
        # Drops expired sessions and login failures, but not those of a
        case(OWN, lambda w: [secrets.token_bytes(32)]),
    ],
    "app.study_log(date,date)": [
        # The day of a's note, and of nothing of b's
        case(NO_ROW, lambda w: [DAY_A, DAY_A]),
        # a's day is inside the range but not sent: shown, it would be a leak
        case(OWN, lambda w: [DAY_A - timedelta(days=28), DAY_B]),
    ],
    "app.study_note_get(uuid)": [
        case(NO_ROW, lambda w: [w.a.note]),
        case(NO_ROW, lambda w: [w.a.trashed_note]),
    ],
    "app.study_note_restore(uuid)": [
        case(NO_ROW, lambda w: [w.a.trashed_note]),
        case(NO_ROW, lambda w: [w.a.note]),
    ],
    "app.study_note_save(jsonb)": [
        case(OWN, lambda w: [Jsonb({"topic_id": str(w.b.topic), "body": w.a.name})]),
        case(UNKNOWN_TOPIC, lambda w: [Jsonb({"topic_id": str(w.a.topic), "body": "Taken"})]),
        case(
            UNKNOWN_TOPIC,
            lambda w: [Jsonb({"topic_id": str(w.a.archived_topic), "body": "Taken"})],
        ),
        case(NO_ROW, lambda w: [note_update(w.a.note, w.a.note_updated_at, w.b.topic)]),
        case(ID_TAKEN, lambda w: [new_note(w, w.a.note)]),
        case(ID_TAKEN, lambda w: [new_note(w, w.a.trashed_note)]),
    ],
    "app.study_note_trash(uuid)": [
        case(NO_ROW, lambda w: [w.a.note]),
        case(NO_ROW, lambda w: [w.a.trashed_note]),
        # Purges the old trash of b, never that of a
        case(OWN, lambda w: [w.b.note]),
    ],
    "app.study_notes_list(uuid,boolean,jsonb,integer)": [
        case(NO_ROW, lambda w: [w.a.topic, True, None, 50]),
        case(NO_ROW, lambda w: [w.a.topic, False, None, 50]),
        case(NO_ROW, lambda w: [w.a.archived_topic, True, None, 50]),
        case(OWN, lambda w: [w.b.topic, True, None, 50]),
    ],
    "app.study_notes_trash_list(jsonb,integer)": [case(OWN, lambda w: [None, 50])],
    "app.study_search(text,uuid,integer)": [
        # A phrase: 'of_a' is the two words 'of' and 'a' under the 'simple' parser
        case(NO_ROW, lambda w: [f'"note body {w.a.name}"', None, 50]),
        case(NO_ROW, lambda w: [f'"note title {w.a.name}"', None, 50]),
        case(NO_ROW, lambda w: [f'"note body {w.a.name}"', w.a.topic, 50]),
        case(NO_ROW, lambda w: [f'"trashed body {w.a.name}"', w.a.archived_topic, 50]),
        # b's own word, in a topic of a
        case(NO_ROW, lambda w: [f'"note body {w.b.name}"', w.a.topic, 50]),
        case(OWN, lambda w: [f'"note body {w.b.name}"', None, 50]),
        case(OWN, lambda w: [f'"note body {w.b.name}"', w.b.topic, 50]),
    ],
    "app.study_streak()": [
        # a's last day is not b's: shown, it would be a leak
        case(OWN, lambda w: []),
    ],
    "app.study_topic_archive(uuid)": [case(NO_ROW, lambda w: [w.a.topic])],
    "app.study_topic_create(jsonb)": [
        # A title of a is free for b. a's own text, exactly, so the echo is not a leak
        case(OWN, lambda w: [Jsonb({"title": w.a.name})]),
        case(UNKNOWN_TOPIC, lambda w: [Jsonb({"title": "Taken", "parent_id": str(w.a.topic)})]),
        case(ID_TAKEN, lambda w: [Jsonb({"title": "Taken", "id": str(w.a.topic)})]),
        case(ID_TAKEN, lambda w: [Jsonb({"title": "Taken", "id": str(w.a.archived_topic)})]),
    ],
    "app.study_topic_delete(uuid)": [
        # A child and a note; only a trashed note; nothing. To b, each is unknown
        case(FALSE, lambda w: [w.a.topic]),
        case(FALSE, lambda w: [w.a.archived_topic]),
        case(FALSE, lambda w: [w.a.empty_topic]),
    ],
    "app.study_topic_move(uuid,uuid,integer)": [
        case(NO_ROW, lambda w: [w.a.topic, None, 0]),
        case(NO_ROW, lambda w: [w.a.archived_topic, None, 0]),
        case(NO_ROW, lambda w: [w.a.archived_topic, w.b.topic, 0]),
        case(UNKNOWN_TOPIC, lambda w: [w.b.archived_topic, w.a.topic, 0]),
    ],
    "app.study_topic_restore(uuid)": [case(NO_ROW, lambda w: [w.a.archived_topic])],
    "app.study_topic_update(uuid,jsonb)": [
        case(NO_ROW, lambda w: [w.a.topic, TAKEN_TITLE]),
        case(NO_ROW, lambda w: [w.a.archived_topic, Jsonb({"status": "done"})]),
    ],
    "app.study_topics_tree(boolean)": [
        case(OWN, lambda w: [False]),
        case(OWN, lambda w: [True]),
    ],
    # Always a row per week; the counts are numbers, which the leak check does not see:
    # test_study_log_functions.py checks that a's notes count nowhere for b
    "app.study_week_totals(date,date)": [
        case(OWN, lambda w: [DAY_A, DAY_A]),
        case(OWN, lambda w: [DAY_A - timedelta(days=28), DAY_B]),
    ],
    "app.tags_list()": [case(OWN, lambda w: [])],
    "app.tracker_create(jsonb)": [
        case(OWN, lambda w: [new_tracker(w, name=w.a.name)]),
        case(UNKNOWN_METRIC, lambda w: [new_tracker(w, craving_metric_id=str(w.a.metric))]),
        case(ID_TAKEN, lambda w: [new_tracker(w, id=str(w.a.tracker))]),
    ],
    "app.tracker_update(uuid,jsonb)": [
        case(NO_ROW, lambda w: [w.a.tracker, TAKEN]),
        case(
            UNKNOWN_METRIC,
            lambda w: [w.b.tracker, Jsonb({"craving_metric_id": str(w.a.metric)})],
        ),
    ],
    "app.tracker_upsert(jsonb)": [
        case(OWN, lambda w: [new_tracker(w, name=w.a.name)]),
        case(UNKNOWN_METRIC, lambda w: [new_tracker(w, craving_metric_key=w.a.key)]),
    ],
    "app.trackers_list()": [case(OWN, lambda w: [])],
    "app.user_create(jsonb)": [
        case(
            NOT_UNIQUE,
            lambda w: [
                Jsonb({"email": w.a.user.email, "password_hash": "x", "timezone": "Etc/UTC"})
            ],
        )
    ],
    "app.user_set_timezone(text)": [case(OWN, lambda w: ["Asia/Tokyo"])],
}

EXEMPT: dict[str, str] = {
    "app.client_id(jsonb,text)": (
        "reads no table: parses the client id of a payload; not granted to the API"
    ),
    "app.current_user_id()": "reads no table; every policy uses it",
    "app.entry_metrics_check()": "trigger: it cannot be called",
    "app.health_check()": "reads no data of a user",
    "app.login_attempt_start(text)": "login: counts for any email, before any tenant is known",
    "app.login_ip_attempt_start(bytea)": "login: counts per client IP, before any tenant is known",
    "app.session_delete(bytea)": "the token decides whose session it is, not the current user",
    "app.study_max_depth()": "IMMUTABLE constant 6 that reads no table; not granted to the API",
    "app.study_topic_path(uuid)": (
        "not granted to the API; called by the note functions as the owner, under RLS, so"
        " another user's topic has no path"
    ),
    "app.study_unaccent(text)": (
        "IMMUTABLE wrapper of public.unaccent for the search column; reads no table,"
        " not granted to the API"
    ),
    "app.session_get(bytea)": "the token decides whose session it is; no tenant is known yet",
    "app.user_get_by_email(text)": "login: runs before any tenant is known",
    "app.user_set_password(text,text)": "the CLI's, for any user by email; not open to the API",
    "app.user_delete(text)": "the CLI's, for any user by email; not open to the API",
}


# --- Two users with rows in every table ---


def call(signature: str, args: Sequence[object]) -> bytes:
    schema, name = signature.partition("(")[0].split(".")
    placeholders = sql.SQL(", ").join([sql.Placeholder()] * len(args))
    statement = sql.SQL("SELECT * FROM {}({})").format(sql.Identifier(schema, name), placeholders)
    return statement.as_bytes()


def fill(tenants: Tenants, user: Tenant, day: date, name: str, key: str) -> Rows:
    with tenants.as_user(user) as conn:

        def new(function: str, *args: object) -> UUID:
            (row,) = query(conn, call(f"app.{function}", args), *args)
            return row["id"]

        definition = {**WATER, "key": key, "name": f"Metric {name}", "unit": f"unit {name}"}
        metric = new("metric_define", Jsonb(definition))
        day_text = day.isoformat()
        texts = {"title": f"Title {name}", "body": f"Body {name}", "tags": [name]}
        entry_payload = {"entry_date": day_text, **texts, "metrics": {str(metric): 5}}
        entry = new("entry_create", Jsonb(entry_payload))
        kpi = new("kpi_create", Jsonb({**new_kpi(metric), "name": f"KPI {name}"}))
        tracker = new("tracker_create", Jsonb({"name": name, "started_on": day_text}))
        lapse = {"lapse_on": day_text, "note": f"Note {name}"}
        kept = new("lapse_create", tracker, Jsonb(lapse))
        voided = new("lapse_create", tracker, Jsonb(lapse))
        new("lapse_void", voided, f"Reason {name}")

        # Not as app.metrics_seed writes it
        (mood,) = (
            m for m in query(conn, call("app.metrics_list", [True]), True) if m["key"] == "mood"
        )
        new("metric_update", mood["id"], Jsonb({"name": f"Mood {name}"}))

        topic = new("study_topic_create", Jsonb({"title": f"Topic {name}"}))
        child = {"title": f"Subtopic {name}", "parent_id": str(topic), "status": "paused"}
        archived_topic = new("study_topic_create", Jsonb(child))
        note_texts = {
            "title": f"Note title {name}",
            "body": f"Note body {name}",
            "source_label": f"Source {name}",
            "source_url": f"https://example.com/{name}",
        }
        saved = {"topic_id": str(topic), "note_date": day_text, "minutes": 25, **note_texts}
        note_payload = Jsonb(saved)
        (note_row,) = query(conn, call("app.study_note_save", [note_payload]), note_payload)
        hidden = {"topic_id": str(archived_topic), "body": f"Trashed body {name}"}
        trashed_note = new("study_note_save", Jsonb(hidden))
        new("study_note_trash", trashed_note)
        new("study_topic_archive", archived_topic)
        empty_topic = new("study_topic_create", Jsonb({"title": f"Empty topic {name}"}))

    token_hash = new_session(tenants, user)
    return Rows(
        user,
        day,
        name,
        key,
        token_hash,
        metric,
        entry,
        kpi,
        tracker,
        kept,
        voided,
        topic,
        archived_topic,
        empty_topic,
        note_row["id"],
        note_row["updated_at"],
        trashed_note,
    )


@pytest.fixture
def world(migrated_db: TestDatabase, superuser: psycopg.Connection, tenants: Tenants) -> World:
    world = World(
        db=migrated_db,
        superuser=superuser,
        a=fill(tenants, tenants.a, DAY_A, "of_a", "key_a"),
        b=fill(tenants, tenants.b, DAY_B, "of_b", "key_b"),
    )
    revise(superuser, world.a.user, world.a.entry, "of_a")
    revise(superuser, world.b.user, world.b.entry, "of_b")
    # For app.session_create, app.metrics_seed and the purge of app.study_note_trash to act on
    expire = b"UPDATE app.sessions SET expires_at = now() - interval '1 hour' WHERE token_hash = %s"
    remove = b"DELETE FROM app.metric_definitions WHERE key = 'energy' AND user_id = %s"
    old_trash = b"UPDATE app.study_notes SET deleted_at = now() - interval '31 days' WHERE id = %s"
    changes: list[tuple[bytes, object]] = [
        (expire, new_session(tenants, tenants.a)),
        (remove, tenants.a.id),
        (remove, tenants.b.id),
        (old_trash, world.a.trashed_note),
        (old_trash, world.b.trashed_note),
    ]
    for statement, arg in changes:
        assert superuser.execute(statement, (arg,)).rowcount == 1
    # Last: a new session clears the failures
    for user in (tenants.a, tenants.b):
        query(superuser, call("app.login_attempt_start", [user.email]), user.email)
        key = ip_hash_of(user)
        query(superuser, call("app.login_ip_attempt_start", [key]), key)
    return world


def ip_hash_of(user: Tenant) -> bytes:
    """Stands for the HMAC of the address the user logs in from."""
    return sha256(f"client ip of {user.email}")


def snapshot(superuser: psycopg.Connection, user: Tenant) -> dict[str, list[object]]:
    """The user and all their rows, by table: every table with a user_id, also a new one."""
    statement = "SELECT to_jsonb(t) AS row FROM app.{} t WHERE {} = %s ORDER BY to_jsonb(t)"
    tables = {table: "user_id" for table in catalog.tables_with_a_user(superuser)}
    rows = {
        table: [r["row"] for r in query(superuser, statement.format(table, key).encode(), user.id)]
        for table, key in {"users": "id", **tables}.items()
    }
    # Has no user_id, but belongs to the user of the email
    failures = statement.format("login_attempts", "email_hash").encode()
    rows["login_attempts"] = [r["row"] for r in query(superuser, failures, sha256(user.email))]
    # Has no user either, but is of the address the user logs in from
    ip_failures = statement.format("login_ip_attempts", "ip_hash").encode()
    rows["login_ip_attempts"] = [r["row"] for r in query(superuser, ip_failures, ip_hash_of(user))]
    return rows


def texts(value: object) -> Iterator[str]:
    """Every text in a value, written as to_jsonb does. Not numbers: those of a are not unique."""
    match value:
        case Jsonb():
            yield from texts(value.obj)
        case Mapping():
            for key, item in cast(Mapping[object, object], value).items():
                yield from texts(key)
                yield from texts(item)
        case list() | tuple():
            for item in cast(Sequence[object], value):
                yield from texts(item)
        case bytes():
            yield f"\\x{value.hex()}"
        case datetime() | date():
            yield value.isoformat()
        case str() | UUID():
            yield str(value)
        case _:
            pass


# --- Running a case ---


def role_url(world: World, signature: str) -> str:
    """Of the API where it may execute the function, else of the owner."""
    open_to_api = signature in catalog.functions_open_to_api(world.superuser)
    return world.db.api_url if open_to_api else world.db.owner_url


def run(world: World, signature: str, args: list[object]) -> list[DictRow] | psycopg.Error:
    """The call as b, committed."""
    with psycopg.connect(role_url(world, signature)) as conn:
        set_user(conn, world.b.user.id)
        try:
            with conn.transaction():
                return query(conn, call(signature, args), *args)
        except psycopg.Error as error:
            return error


def check(world: World, signature: str, case: Case) -> None:
    before = snapshot(world.superuser, world.a.user)
    of_b = set(texts(snapshot(world.superuser, world.b.user)))
    args = case.args(world)

    answer = run(world, signature, args)

    if isinstance(answer, psycopg.Error):
        diag = answer.diag
        shown: object = [diag.message_primary, diag.message_detail, diag.message_hint]
    else:
        shown = answer
    # What b sent is no news to b
    private = set(texts(before)) - of_b - set(texts(args))
    leaked = {secret for secret in private for text in texts(shown) if secret in text}
    assert leaked == set(), f"{signature} shows rows of another user"
    assert snapshot(world.superuser, world.a.user) == before, (
        f"{signature} changes rows of another user"
    )

    expected = case.expected
    if isinstance(expected, Refused):
        assert isinstance(answer, psycopg.Error), f"{signature} is not refused"
        assert answer.sqlstate == expected.sqlstate, f"{signature} is refused otherwise: {answer}"
        assert expected.message in (None, answer.diag.message_primary)
        return
    assert not isinstance(answer, psycopg.Error), f"{signature} fails: {answer}"
    if expected == NO_ROW:
        assert answer == [], f"{signature} answers"
    elif expected == FALSE:
        assert [list(row.values()) for row in answer] == [[False]], f"{signature} is not false"
    else:
        assert answer != [], f"{signature} does not answer"


@pytest.mark.parametrize(
    ("signature", "case"),
    [
        pytest.param(signature, case, id=f"{signature}-{i}")
        for signature, cases in CASES.items()
        for i, case in enumerate(cases)
    ],
)
def test_rows_of_another_user_are_out_of_reach(world: World, signature: str, case: Case) -> None:
    check(world, signature, case)


def test_both_users_have_rows_in_every_table(world: World) -> None:
    """Else the snapshots would miss a change: extend fill for a new table."""
    for user in (world.a.user, world.b.user):
        rows = snapshot(world.superuser, user)
        assert {table for table in rows if not rows[table]} == set()
    private = set(texts(snapshot(world.superuser, world.a.user)))
    assert {str(world.a.entry), "Title of_a", "Reason of_a", world.a.user.email} <= private


# --- No function without a case, no case without a function ---


def uncovered(conn: psycopg.Connection) -> set[str]:
    return catalog.functions(conn) - CASES.keys() - EXEMPT.keys()


def left_behind(conn: psycopg.Connection) -> set[str]:
    return (CASES.keys() | EXEMPT.keys()) - catalog.functions(conn)


def test_every_function_has_a_case_or_an_exemption(owner: psycopg.Connection) -> None:
    assert uncovered(owner) == set()
    assert left_behind(owner) == set()
    assert CASES.keys() & EXEMPT.keys() == set()
    assert [signature for signature, cases in CASES.items() if not cases] == []
    assert [signature for signature, reason in EXEMPT.items() if not reason.strip()] == []


# An overload is a function of its own
@pytest.mark.parametrize("signature", ["app.probe()", "app.entry_get(text)"])
def test_function_without_a_case_is_found(transaction: psycopg.Connection, signature: str) -> None:
    transaction.execute(
        f"CREATE FUNCTION {signature} RETURNS int LANGUAGE sql AS 'SELECT 1'".encode()
    )

    assert uncovered(transaction) == {signature}


@pytest.mark.parametrize("signature", ["app.tags_list()", "app.health_check()"])
def test_case_without_a_function_is_found(transaction: psycopg.Connection, signature: str) -> None:
    transaction.execute(f"DROP FUNCTION {signature}".encode())

    assert left_behind(transaction) == {signature}


# --- A function that ignores isolation fails its case ---

# Made by the superuser, whose definer functions bypass even FORCE ROW LEVEL SECURITY
PROBES = b"""
CREATE FUNCTION app.probe_get(p_id uuid) RETURNS TABLE (title text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp
AS $$ SELECT e.title FROM app.entries e WHERE e.id = p_id $$;

CREATE FUNCTION app.probe_list() RETURNS TABLE (title text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp
AS $$ SELECT e.title FROM app.entries e $$;

CREATE FUNCTION app.probe_found(p_id uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp
AS $$ SELECT EXISTS (SELECT FROM app.entries e WHERE e.id = p_id) $$;

CREATE FUNCTION app.probe_count(p_id uuid) RETURNS TABLE (n int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp
AS $$ SELECT 1 FROM app.entries e WHERE e.id = p_id $$;

CREATE FUNCTION app.probe_write(p_id uuid) RETURNS boolean
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
AS $$ UPDATE app.entries SET title = 'Taken' WHERE id = p_id; SELECT false $$;

CREATE FUNCTION app.probe_accept(p_id uuid) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = app, pg_temp
AS $$ BEGIN
  IF NOT EXISTS (SELECT FROM app.entries e WHERE e.id = p_id) THEN
    RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
  END IF;
  RETURN true;
END $$;

CREATE FUNCTION app.probe_quote(p_id uuid) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = app, pg_temp
AS $$ BEGIN
  RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422',
    DETAIL = coalesce((SELECT e.title FROM app.entries e WHERE e.id = p_id), 'none');
END $$;
"""

# Signature -> its case, and what is said when it fails
PROBE_CASES: dict[str, tuple[Case, str]] = {
    "app.probe_get(uuid)": (case(NO_ROW, lambda w: [w.a.entry]), "shows rows"),
    "app.probe_list()": (case(OWN, lambda w: []), "shows rows"),
    "app.probe_found(uuid)": (case(FALSE, lambda w: [w.a.entry]), "is not false"),
    "app.probe_count(uuid)": (case(NO_ROW, lambda w: [w.a.entry]), "answers"),
    "app.probe_write(uuid)": (case(FALSE, lambda w: [w.a.entry]), "changes rows"),
    "app.probe_accept(uuid)": (case(UNKNOWN_METRIC, lambda w: [w.a.entry]), "is not refused"),
    "app.probe_quote(uuid)": (case(UNKNOWN_METRIC, lambda w: [w.a.entry]), "shows rows"),
}


@pytest.fixture
def probes(superuser: psycopg.Connection) -> Iterator[None]:
    signatures = ", ".join(PROBE_CASES)
    with superuser.transaction():
        superuser.execute(PROBES)
        superuser.execute(f"GRANT EXECUTE ON FUNCTION {signatures} TO journey_api".encode())
    yield
    superuser.execute(f"DROP FUNCTION {signatures}".encode())


@pytest.mark.parametrize("signature", PROBE_CASES)
@pytest.mark.usefixtures("probes")
def test_function_that_ignores_isolation_fails_its_case(world: World, signature: str) -> None:
    probe, message = PROBE_CASES[signature]

    with pytest.raises(AssertionError, match=f"{re.escape(signature)} {message}"):
        check(world, signature, probe)


@pytest.mark.parametrize("signature", PROBE_CASES)
@pytest.mark.usefixtures("probes")
def test_the_same_function_with_isolation_passes(world: World, signature: str) -> None:
    world.superuser.execute(f"ALTER FUNCTION {signature} OWNER TO journey_owner".encode())

    check(world, signature, PROBE_CASES[signature][0])


# --- Each function is named in a behavior test ---

TESTS = Path(__file__).parent
# test_tenancy.py lists every signature without a call
NO_BEHAVIOR = {Path(__file__).name, "test_tenancy.py"}


def behavior_tests() -> str:
    """Cheap and weak: finds a forgotten function, not a poor test."""
    files = sorted(TESTS.glob("test_*.py"))
    return "\n".join(f.read_text(encoding="utf-8") for f in files if f.name not in NO_BEHAVIOR)


def unnamed(conn: psycopg.Connection, tests: str) -> set[str]:
    triggers = catalog.trigger_functions(conn)
    # A trigger function is matched through its triggers: switching one off does not test it
    patterns = {
        signature: [rf"(?<!DISABLE TRIGGER ){name}" for name in triggers[signature]]
        if signature in triggers
        else [rf"{re.escape(signature.partition('(')[0])}\("]
        for signature in catalog.functions(conn)
    }
    return {
        signature
        for signature, names in patterns.items()
        if not names or not all(re.search(name, tests) for name in names)
    }


def test_every_function_is_named_in_a_behavior_test(owner: psycopg.Connection) -> None:
    assert unnamed(owner, behavior_tests()) == set()


def test_function_without_a_behavior_test_is_found(transaction: psycopg.Connection) -> None:
    tests = behavior_tests()
    transaction.execute("CREATE FUNCTION app.probe_named() RETURNS int LANGUAGE sql AS 'SELECT 1'")
    transaction.execute(
        "CREATE FUNCTION app.probe_check() RETURNS trigger LANGUAGE plpgsql"
        " AS 'BEGIN RETURN NEW; END'"
    )
    both = {"app.probe_named()", "app.probe_check()"}
    assert unnamed(transaction, tests) == both

    transaction.execute(
        "CREATE TRIGGER probe_trigger BEFORE INSERT ON app.tags"
        " FOR EACH ROW EXECUTE FUNCTION app.probe_check()"
    )
    assert unnamed(transaction, tests + "DISABLE TRIGGER probe_trigger") == both

    tests += "SELECT app.probe_named() def test_probe_trigger"
    assert unnamed(transaction, tests) == set()
