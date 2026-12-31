from collections.abc import Iterator
from datetime import date, time, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.errors import (
    CheckViolation,
    ForeignKeyViolation,
    InsufficientPrivilege,
    UniqueViolation,
)
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from client_ids import UNUSABLE_IN_SQL
from concurrency import race
from conftest import Tenants, TestDatabase, create_user, raises_code
from database import (
    API_DIR,
    function_definitions,
    rebuild_database,
    upgrade,
    upgrade_to_head,
)
from metrics import on, query, set_user

# Before any test that moves the start or a lapse
START = date(2026, 3, 1)
TABLES = ["abstinence_trackers", "abstinence_lapses"]
FUNCTIONS_AT_0011 = Path(__file__).with_name("functions_at_0011.sql")


def payload(fields: dict[str, object]) -> Jsonb:
    return Jsonb({k: v.isoformat() if isinstance(v, date | time) else v for k, v in fields.items()})


def today(conn: psycopg.Connection) -> date:
    """The same for the whole transaction, also over midnight."""
    (row,) = query(conn, b"SELECT current_date AS today")
    return row["today"]


def create(conn: psycopg.Connection, started_on: date = START, **fields: object) -> DictRow:
    fields = {"name": f"t{uuid4().hex}", "started_on": started_on, **fields}
    (row,) = query(conn, b"SELECT * FROM app.tracker_create(%s)", payload(fields))
    return row


def update(conn: psycopg.Connection, tracker: UUID, **fields: object) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.tracker_update(%s, %s)", tracker, payload(fields))


def trackers(conn: psycopg.Connection) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.trackers_list()")


def log(conn: psycopg.Connection, tracker: UUID, day: date, **fields: object) -> DictRow:
    (row,) = try_log(conn, tracker, day, **fields)
    return row


def try_log(conn: psycopg.Connection, tracker: UUID, day: date, **fields: object) -> list[DictRow]:
    fields = {"lapse_on": day, **fields}
    return query(conn, b"SELECT * FROM app.lapse_create(%s, %s)", tracker, payload(fields))


def edit(conn: psycopg.Connection, lapse: UUID, **fields: object) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.lapse_update(%s, %s)", lapse, payload(fields))


def void(conn: psycopg.Connection, lapse: UUID, reason: str | None = None) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.lapse_void(%s, %s)", lapse, reason)


def unvoid(conn: psycopg.Connection, lapse: UUID) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.lapse_unvoid(%s)", lapse)


def undo(conn: psycopg.Connection, lapse: UUID) -> bool:
    (row,) = query(conn, b"SELECT app.lapse_undo(%s) AS undone", lapse)
    return row["undone"]


def lapses(conn: psycopg.Connection, tracker: UUID, voided: bool | None = False) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.lapses_list(%s, %s)", tracker, voided)


def statuses(conn: psycopg.Connection, tracker: UUID) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.abstinence_status(%s)", tracker)


def status(conn: psycopg.Connection, tracker: UUID) -> tuple[int, int, int, date | None]:
    """current_days, longest_days, lapses, last_lapse_on"""
    (row,) = statuses(conn, tracker)
    return row["current_days"], row["longest_days"], row["lapses"], row["last_lapse_on"]


def set_time_zone(conn: psycopg.Connection, zone: str) -> None:
    conn.execute("SELECT set_config('TimeZone', %s, true)", (zone,))


def set_clock(conn: psycopg.Connection, clock: time) -> None:
    """A time zone in which it is now this hour and minute. now() is fixed in a transaction."""
    (utc,) = query(conn, b"SELECT now() AT TIME ZONE 'UTC' AS now")
    # POSIX counts offsets west of UTC; Postgres takes whole minutes
    west = utc["now"].hour * 60 + utc["now"].minute - (clock.hour * 60 + clock.minute)
    sign = "-" if west < 0 else ""
    set_time_zone(conn, f"<X>{sign}{abs(west) // 60:02}:{abs(west) % 60:02}")
    (row,) = query(conn, b"SELECT to_char(localtimestamp, 'HH24:MI') AS clock")
    assert row["clock"] == clock.strftime("%H:%M")


# --- Trackers ---


def test_create_and_list(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        b = create(conn, name="Sugar")
        a = create(conn, name="Caffeine", active=False)

        assert b == {
            "id": b["id"],
            "name": "Sugar",
            "started_on": START,
            "active": True,
            "craving_metric_id": None,
        }
        assert a["active"] is False
        assert trackers(conn) == [a, b]


def test_update_changes_what_it_is_given(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn, name="Sugar")
        i = tracker["id"]

        assert update(conn, i) == [tracker]
        assert update(conn, i, name=None, started_on=None, active=None) == [tracker]
        assert update(conn, i, active=False) == [{**tracker, "active": False}]
        assert update(conn, i, name="Sweets") == [{**tracker, "name": "Sweets", "active": False}]
        changed = {
            "name": "Sugar",
            "started_on": date(2026, 2, 1),
            "active": True,
            "craving_metric_id": None,
        }
        assert update(conn, i, name="Sugar", started_on=date(2026, 2, 1), active=True) == [
            {"id": i, **changed}
        ]
        assert trackers(conn) == [{"id": i, **changed}]


def test_craving_metric_link(tenants: Tenants) -> None:
    with tenants.as_user(tenants.b) as conn:
        (foreign_metric,) = query(conn, b"SELECT id FROM app.metrics_list(false) LIMIT 1")
        foreign_id = str(foreign_metric["id"])

    with tenants.as_user(tenants.a) as conn:
        own = query(conn, b"SELECT id FROM app.metrics_list(false) LIMIT 2")
        first_id, second_id = own[0]["id"], own[1]["id"]

        tracker = create(conn, name="Caffeine", craving_metric_id=str(first_id))
        assert tracker["craving_metric_id"] == first_id

        # Absent key keeps the link; explicit null clears it
        assert update(conn, tracker["id"], name="Coffee") == [
            {**tracker, "name": "Coffee", "craving_metric_id": first_id}
        ]
        assert update(conn, tracker["id"], craving_metric_id=str(second_id)) == [
            {**tracker, "name": "Coffee", "craving_metric_id": second_id}
        ]
        assert update(conn, tracker["id"], craving_metric_id=None) == [
            {**tracker, "name": "Coffee", "craving_metric_id": None}
        ]

        # Unknown, non-UUID, and foreign metric IDs are all rejected with unknown_metric
        for bad in (str(uuid4()), "not-a-uuid", foreign_id):
            with raises_code("JL422", "unknown_metric"), conn.transaction():
                create(conn, name=f"bad-{uuid4().hex}", craving_metric_id=bad)
            with raises_code("JL422", "unknown_metric"), conn.transaction():
                update(conn, tracker["id"], craving_metric_id=bad)


def test_name_is_taken_only_within_one_user(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        create(conn, name="Sugar")
        other = create(conn, name="Caffeine")
        with raises_code("JL409", "tracker_exists"), conn.transaction():
            create(conn, name="Sugar")
        with raises_code("JL409", "tracker_exists"), conn.transaction():
            update(conn, other["id"], name="Sugar")
        assert update(conn, other["id"], name="Caffeine") == [other]
    with tenants.as_user(tenants.b) as conn:
        create(conn, name="Sugar")


def test_start_cannot_be_in_the_future(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now)
        for day in (now + timedelta(1), date.max):
            with raises_code("JL422", "date_in_future"), conn.transaction():
                create(conn, day)
            with raises_code("JL422", "date_in_future"), conn.transaction():
                update(conn, tracker["id"], started_on=day)
        assert trackers(conn) == [tracker]


def test_unknown_tracker(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tomorrow = today(conn) + timedelta(1)
        for i in (uuid4(),):
            assert update(conn, i, name="Other") == []
            assert update(conn, i, started_on=tomorrow) == []
            assert try_log(conn, i, START) == []
            assert try_log(conn, i, tomorrow) == []
            assert lapses(conn, i) == lapses(conn, i, True) == []
            assert statuses(conn, i) == []


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO app.abstinence_trackers (name, started_on) VALUES (' ', '2026-03-01')",
        "INSERT INTO app.abstinence_trackers (name, started_on) VALUES ('x', '-infinity')",
        "INSERT INTO app.abstinence_lapses (tracker_id, lapse_on) VALUES (%(t)s, '-infinity')",
        "INSERT INTO app.abstinence_lapses (tracker_id, lapse_on, void_reason)"
        " VALUES (%(t)s, '2026-03-01', 'x')",
    ],
)
def test_tables_reject(transaction: psycopg.Connection, tenants: Tenants, statement: str) -> None:
    set_user(transaction, tenants.a.id)
    tracker = create(transaction)["id"]

    with pytest.raises(CheckViolation):
        transaction.execute(statement.encode(), {"t": tracker})


def test_table_has_one_tracker_per_name(transaction: psycopg.Connection, tenants: Tenants) -> None:
    set_user(transaction, tenants.a.id)
    create(transaction, name="Sugar")

    with pytest.raises(UniqueViolation):
        transaction.execute(
            "INSERT INTO app.abstinence_trackers (name, started_on) VALUES ('Sugar', '2026-03-01')"
        )


# --- Status ---


def test_first_day_counts(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        assert status(conn, create(conn, now)["id"]) == (1, 1, 0, None)
        # As from Mar 1 to Mar 28
        tracker = create(conn, now - timedelta(27))
        assert status(conn, tracker["id"]) == (28, 28, 0, None)
        assert statuses(conn, tracker["id"])[0]["started_on"] == now - timedelta(27)


def test_lapse_resets_the_current_days_only(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(27))["id"]

        log(conn, tracker, now - timedelta(7))
        assert status(conn, tracker) == (7, 20, 1, now - timedelta(7))
        log(conn, tracker, now - timedelta(7))
        assert status(conn, tracker) == (7, 20, 2, now - timedelta(7))
        log(conn, tracker, now)
        assert status(conn, tracker) == (0, 20, 3, now)


@pytest.mark.parametrize(
    ("back", "expected"),
    # Started nine days ago: ten days with today
    [(9, (9, 9)), (8, (8, 8)), (5, (5, 5)), (1, (1, 8)), (0, (0, 9))],
)
def test_lapse_day_does_not_count(tenants: Tenants, back: int, expected: tuple[int, int]) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        log(conn, tracker, now - timedelta(back))

        assert status(conn, tracker)[:2] == expected


def test_status_counts_only_its_tracker(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        one, two = create(conn, now - timedelta(9))["id"], create(conn, now)["id"]
        log(conn, two, now)

        assert status(conn, one) == (10, 10, 0, None)
        assert status(conn, two) == (0, 0, 1, now)
        assert lapses(conn, one) == []


def test_day_changes_at_midnight_in_the_time_zone(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        # now() is fixed in a transaction. Offsets of whole minutes, the only ones Postgres
        # accepts, put it at 23:59 and 00:00 local time; POSIX counts them west of UTC.
        (utc,) = query(conn, b"SELECT now() AT TIME ZONE 'UTC' AS now")
        minutes = utc["now"].hour * 60 + utc["now"].minute
        seen: list[tuple[date, int]] = []
        for west, expected in ((minutes + 1, "23:59"), (minutes, "00:00")):
            set_time_zone(conn, f"<X>{west // 60:02}:{west % 60:02}")
            (clock,) = query(conn, b"SELECT to_char(localtimestamp, 'HH24:MI') AS clock")
            assert clock["clock"] == expected
            tomorrow = today(conn) + timedelta(1)
            with raises_code("JL422", "date_in_future"), conn.transaction():
                log(conn, tracker, tomorrow)
            seen.append((today(conn), status(conn, tracker)[0]))

        (before, days_before), (after, days_after) = seen
        assert (after, days_after) == (before + timedelta(1), days_before + 1)


def test_dates_that_a_new_time_zone_puts_in_the_future(tenants: Tenants) -> None:
    """From UTC+14 to UTC-12 a day is one or two days ahead."""
    with tenants.as_user(tenants.a) as conn:
        set_time_zone(conn, "Pacific/Kiritimati")
        east = today(conn)
        new, old = create(conn, east), create(conn, east - timedelta(9))
        lapse = log(conn, old["id"], east)
        set_time_zone(conn, "Etc/GMT+12")
        ahead = (east - today(conn)).days
        assert ahead in (1, 2)

        assert status(conn, new["id"]) == (0, 0, 0, None)
        days = 10 - ahead
        assert status(conn, old["id"]) == (days, days, 1, east)
        # What does not change is not checked again
        assert len(update(conn, new["id"], name="Renamed", started_on=east)) == 1
        assert edit(conn, lapse["id"], note="x", lapse_on=east) == [{**lapse, "note": "x"}]
        with raises_code("JL422", "date_in_future"), conn.transaction():
            edit(conn, lapse["id"], lapse_on=east + timedelta(1))


@pytest.mark.parametrize("ahead", [1, 2])
def test_start_ahead_of_today(
    transaction: psycopg.Connection, tenants: Tenants, ahead: int
) -> None:
    # At any hour, unlike time zones, which are two days apart for two hours a day only
    set_user(transaction, tenants.a.id)
    tracker = create(transaction)["id"]
    transaction.execute(
        "UPDATE app.abstinence_trackers SET started_on = current_date + %s WHERE id = %s",
        (ahead, tracker),
    )

    assert status(transaction, tracker) == (0, 0, 0, None)


# --- Lapses ---


def test_create_returns_the_lapse(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        lapse = log(conn, tracker, date(2026, 3, 9), note="Cake")

        assert lapse == {
            "id": lapse["id"],
            "tracker_id": tracker,
            "lapse_on": date(2026, 3, 9),
            "lapse_time": None,
            "note": "Cake",
            "created_at": lapse["created_at"],
            "voided_at": None,
            "void_reason": None,
        }
        assert lapses(conn, tracker) == [lapse]
        assert log(conn, tracker, START)["note"] == ""
        assert log(conn, tracker, START, note=None)["note"] == ""


def test_lapses_are_newest_first(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        for day in (4, 9, 6):
            log(conn, tracker, date(2026, 3, day))

        assert [row["lapse_on"].day for row in lapses(conn, tracker)] == [9, 6, 4]


def test_lapse_is_between_the_start_and_today(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, START)["id"]
        lapse = log(conn, tracker, START)
        log(conn, tracker, now)

        for day, state, code in (
            (START - timedelta(1), "JL409", "lapse_before_start"),
            (now + timedelta(1), "JL422", "date_in_future"),
            (date.min, "JL409", "lapse_before_start"),
            (date.max, "JL422", "date_in_future"),
        ):
            with raises_code(state, code), conn.transaction():
                log(conn, tracker, day)
            with raises_code(state, code), conn.transaction():
                edit(conn, lapse["id"], lapse_on=day)
        assert len(lapses(conn, tracker)) == 2


def test_edit_changes_what_it_is_given(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        lapse = log(conn, tracker, now - timedelta(4), note="Cake")
        i = lapse["id"]

        assert edit(conn, i) == edit(conn, i, lapse_on=None, note=None) == [lapse]
        assert edit(conn, i, note="") == [{**lapse, "note": ""}]
        assert status(conn, tracker) == (4, 5, 1, now - timedelta(4))
        moved = {**lapse, "note": "", "lapse_on": now - timedelta(2)}
        assert edit(conn, i, lapse_on=now - timedelta(2)) == [moved]
        assert status(conn, tracker) == (2, 7, 1, now - timedelta(2))


def test_voided_lapse_counts_nowhere(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(27))["id"]
        kept = log(conn, tracker, now - timedelta(20))
        lapse = log(conn, tracker, now - timedelta(3))
        before = (3, 16, 2, now - timedelta(3))
        assert status(conn, tracker) == before

        (voided,) = void(conn, lapse["id"], "Wrong day")
        assert voided["voided_at"] is not None
        assert voided == {**lapse, "voided_at": voided["voided_at"], "void_reason": "Wrong day"}
        assert status(conn, tracker) == (20, 20, 1, now - timedelta(20))
        assert lapses(conn, tracker) == lapses(conn, tracker, None) == [kept]
        assert lapses(conn, tracker, True) == [voided]

        assert unvoid(conn, lapse["id"]) == [lapse]
        assert status(conn, tracker) == before
        assert lapses(conn, tracker) == [lapse, kept]
        assert lapses(conn, tracker, True) == []


def test_only_lapse_voided(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        void(conn, log(conn, tracker, now)["id"])

        assert status(conn, tracker) == (10, 10, 0, None)


def test_reason_is_optional(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        for reason in (None, "", " "):
            (voided,) = void(conn, log(conn, tracker, START)["id"], reason)
            assert (voided["voided_at"] is not None, voided["void_reason"]) == (True, None)


def test_voiding_again_keeps_the_time(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        lapse = log(conn, create(conn)["id"], START)["id"]
        (first,) = void(conn, lapse, "One")
    with tenants.as_user(tenants.a) as conn:
        assert void(conn, lapse, "Two") == [{**first, "void_reason": "Two"}]
        assert len(unvoid(conn, lapse)) == 1
        (again,) = unvoid(conn, lapse)
        assert (again["voided_at"], again["void_reason"]) == (None, None)


def test_start_cannot_pass_a_lapse(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)
        i = tracker["id"]
        first, second = (log(conn, i, date(2026, 3, day)) for day in (5, 9))
        with raises_code("JL409", "lapse_before_start"), conn.transaction():
            update(conn, i, started_on=date(2026, 3, 6))
        assert trackers(conn) == [tracker]
        assert len(update(conn, i, started_on=date(2026, 3, 5))) == 1

        # A voided one does not hold the start, so un-voiding checks it
        void(conn, first["id"])
        assert len(update(conn, i, started_on=date(2026, 3, 6))) == 1
        with raises_code("JL409", "lapse_before_start"), conn.transaction():
            unvoid(conn, first["id"])
        assert [row["id"] for row in lapses(conn, i, True)] == [first["id"]]
        assert [row["id"] for row in lapses(conn, i)] == [second["id"]]

        # Its note can be edited, and its date moved to where it can return
        assert len(edit(conn, first["id"], note="x", lapse_on=date(2026, 3, 5))) == 1
        assert len(edit(conn, first["id"], lapse_on=date(2026, 3, 6))) == 1
        assert len(unvoid(conn, first["id"])) == 1


def test_start_ignores_lapses_of_other_trackers(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        one, two = create(conn)["id"], create(conn)["id"]
        log(conn, two, START)

        assert len(update(conn, one, started_on=date(2026, 3, 9))) == 1


def test_unvoid_refuses_a_future_date(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        set_time_zone(conn, "Pacific/Kiritimati")
        lapse = log(conn, create(conn)["id"], today(conn))["id"]
        void(conn, lapse)
        set_time_zone(conn, "Etc/GMT+12")
        with raises_code("JL422", "date_in_future"), conn.transaction():
            unvoid(conn, lapse)


@pytest.mark.parametrize("voided", [False, True])
def test_undo_inside_60_seconds(
    transaction: psycopg.Connection, tenants: Tenants, voided: bool
) -> None:
    set_user(transaction, tenants.a.id)
    tracker = create(transaction)["id"]
    kept, lapse = log(transaction, tracker, START)["id"], log(transaction, tracker, START)["id"]
    if voided:
        void(transaction, lapse)
    age(transaction, lapse, "59.999 seconds")

    assert undo(transaction, lapse) is True
    assert [row["id"] for row in lapses(transaction, tracker)] == [kept]
    assert lapses(transaction, tracker, True) == []
    assert undo(transaction, lapse) is False


@pytest.mark.parametrize("interval", ["60 seconds", "1 day"])
def test_undo_expires(transaction: psycopg.Connection, tenants: Tenants, interval: str) -> None:
    set_user(transaction, tenants.a.id)
    tracker = create(transaction)["id"]
    lapse = log(transaction, tracker, START)["id"]
    age(transaction, lapse, interval)

    with raises_code("JL409", "undo_expired"), transaction.transaction():
        undo(transaction, lapse)
    assert [row["id"] for row in lapses(transaction, tracker)] == [lapse]


def test_editing_does_not_extend_undo(transaction: psycopg.Connection, tenants: Tenants) -> None:
    set_user(transaction, tenants.a.id)
    lapse = log(transaction, create(transaction)["id"], START)["id"]
    age(transaction, lapse, "61 seconds")
    edit(transaction, lapse, note="x", lapse_on=date(2026, 3, 2))
    void(transaction, lapse)
    unvoid(transaction, lapse)

    with raises_code("JL409", "undo_expired"), transaction.transaction():
        undo(transaction, lapse)


def age(conn: psycopg.Connection, lapse: UUID, interval: str) -> None:
    conn.execute(
        "UPDATE app.abstinence_lapses SET created_at = now() - %s::interval WHERE id = %s",
        (interval, lapse),
    )


def test_unknown_lapse(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        lapse = uuid4()
        assert edit(conn, lapse, lapse_on=date.max, note="x") == []
        assert void(conn, lapse) == unvoid(conn, lapse) == []
        assert undo(conn, lapse) is False


def test_everything_goes_with_its_user(owner: psycopg.Connection, tenants: Tenants) -> None:
    user = create_user(owner, f"gone-{uuid4()}@example.com")
    with tenants.as_user(user) as conn:
        log(conn, create(conn)["id"], START)

    owner.execute("DELETE FROM app.users WHERE id = %s", (user.id,))

    with tenants.as_user(user) as conn:
        assert trackers(conn) == []


# --- Client ids ---


def test_tracker_client_id_is_kept_and_a_replay_returns_the_stored_row(tenants: Tenants) -> None:
    client_id = uuid4()
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn, id=str(client_id), name="Sugar")
        assert tracker["id"] == client_id

        # The same name, which it holds itself; another payload; a future start; an unknown metric
        for started_on, fields in (
            (START, {"name": "Sugar"}),
            (START - timedelta(1), {"name": "Other", "active": False}),
            (today(conn) + timedelta(1), {"name": "Other"}),
            (START, {"name": "Other", "craving_metric_id": str(uuid4())}),
        ):
            assert create(conn, started_on, id=str(client_id), **fields) == tracker

        assert trackers(conn) == [tracker]


def test_lapse_client_id_is_kept_and_a_replay_returns_the_stored_row(tenants: Tenants) -> None:
    client_id = uuid4()
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        lapse = log(conn, tracker, date(2026, 3, 5), id=str(client_id), note="Cake")
        assert lapse["id"] == client_id
        assert log(conn, tracker, date(2026, 3, 9), id=str(client_id), note="Other") == lapse

        # Voided, it no longer holds the start, which moves past its date
        (voided,) = void(conn, client_id)
        assert len(update(conn, tracker, started_on=date(2026, 3, 6))) == 1
        assert log(conn, tracker, date(2026, 3, 5), id=str(client_id), note="Cake") == voided

        assert lapses(conn, tracker) == []
        assert lapses(conn, tracker, True) == [voided]


@pytest.mark.parametrize("value", UNUSABLE_IN_SQL)
def test_unusable_client_id_is_refused(tenants: Tenants, value: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        with raises_code("JL422", "invalid_id"), conn.transaction():
            create(conn, id=value)
        with raises_code("JL422", "invalid_id"), conn.transaction():
            log(conn, tracker, START, id=value)

        assert [row["id"] for row in trackers(conn)] == [tracker]
        assert lapses(conn, tracker) == lapses(conn, tracker, True) == []


# --- The time of a lapse ---


def test_lapse_time_is_optional(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        day = date(2026, 3, 9)
        evening = log(conn, tracker, day, lapse_time=time(20, 0))
        unknown = log(conn, tracker, day)
        morning = log(conn, tracker, day, lapse_time=time(8, 15))

        assert evening["lapse_time"] == time(20, 0)
        assert unknown["lapse_time"] is None
        also_unknown = log(conn, tracker, day, lapse_time=None)
        assert also_unknown["lapse_time"] is None
        # Latest first; the unknown ones last within their day. Logged in one transaction, the
        # two unknown ones have the same created_at
        listed = [row["id"] for row in lapses(conn, tracker)]
        assert listed[:2] == [evening["id"], morning["id"]]
        assert set(listed[2:]) == {also_unknown["id"], unknown["id"]}


def test_edit_keeps_sets_and_clears_the_time(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        lapse = log(conn, tracker, date(2026, 3, 9), lapse_time=time(21, 40))
        i = lapse["id"]

        assert edit(conn, i, note="x") == [{**lapse, "note": "x"}]
        assert edit(conn, i, lapse_time=time(7, 5))[0]["lapse_time"] == time(7, 5)
        assert edit(conn, i, lapse_on=None)[0]["lapse_time"] == time(7, 5)
        # Null clears the time, but keeps the date and the note
        (cleared,) = edit(conn, i, lapse_time=None)
        assert cleared == {**lapse, "note": "x", "lapse_time": None}


def test_time_is_not_after_now_today(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        set_clock(conn, time(12, 0))
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]

        # Up to 5 minutes ahead, for a clock a little fast
        assert log(conn, tracker, now, lapse_time=time(12, 5))["lapse_time"] == time(12, 5)
        yesterday = log(conn, tracker, now - timedelta(1), lapse_time=time(23, 59))
        with raises_code("JL422", "time_in_future"), conn.transaction():
            log(conn, tracker, now, lapse_time=time(12, 6))
        with raises_code("JL422", "time_in_future"), conn.transaction():
            edit(conn, yesterday["id"], lapse_on=now)
        with raises_code("JL422", "time_in_future"), conn.transaction():
            edit(conn, yesterday["id"], lapse_on=now, lapse_time=time(18, 0))
        assert edit(conn, yesterday["id"], lapse_on=now, lapse_time=None)[0]["lapse_on"] == now


def test_unvoid_refuses_a_time_now_in_the_future(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        set_clock(conn, time(12, 0))
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        lapse = log(conn, tracker, now, lapse_time=time(11, 0))
        void(conn, lapse["id"])
        set_clock(conn, time(10, 50))
        if today(conn) != now:
            pytest.skip("the new clock is on another day")

        with raises_code("JL422", "time_in_future"), conn.transaction():
            unvoid(conn, lapse["id"])


# --- The time since the last lapse ---


def since(conn: psycopg.Connection, tracker: UUID) -> tuple[time | None, int | None]:
    """last_lapse_time, current_minutes"""
    (row,) = statuses(conn, tracker)
    return row["last_lapse_time"], row["current_minutes"]


def test_since_the_last_lapse(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        set_clock(conn, time(12, 0))
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        assert since(conn, tracker) == (None, None)

        log(conn, tracker, now - timedelta(3), lapse_time=time(8, 0))
        assert since(conn, tracker) == (time(8, 0), 3 * 24 * 60 + 4 * 60)
        assert runs(conn, tracker)[0]["minutes"] == 3 * 24 * 60 + 4 * 60

        # Its time is unknown: that of the lapse before it does not count
        unknown = log(conn, tracker, now - timedelta(2))
        assert since(conn, tracker) == (None, None)
        assert status(conn, tracker) == (2, 6, 2, now - timedelta(2))
        assert runs(conn, tracker)[0]["minutes"] is None

        void(conn, unknown["id"])
        assert since(conn, tracker) == (time(8, 0), 3 * 24 * 60 + 4 * 60)

        log(conn, tracker, now, lapse_time=time(12, 0))
        assert since(conn, tracker) == (time(12, 0), 0)


def test_since_the_latest_lapse_of_the_last_day(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        set_clock(conn, time(12, 0))
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        for clock in (time(9, 0), time(20, 0), None, time(7, 0)):
            log(conn, tracker, now - timedelta(1), lapse_time=clock)

        assert since(conn, tracker) == (time(20, 0), 16 * 60)
        assert runs(conn, tracker)[0]["minutes"] == 16 * 60


def test_since_a_moment_after_now_is_unknown(
    transaction: psycopg.Connection, tenants: Tenants
) -> None:
    set_user(transaction, tenants.a.id)
    set_clock(transaction, time(12, 0))
    now = today(transaction)
    tracker = create(transaction, now - timedelta(9))["id"]
    lapse = log(transaction, tracker, now, lapse_time=time(11, 0))
    # As after a move west: later today, then on a day ahead
    for day, clock in ((now, time(18, 0)), (now + timedelta(1), time(8, 0))):
        transaction.execute(
            "UPDATE app.abstinence_lapses SET lapse_on = %s, lapse_time = %s WHERE id = %s",
            (day, clock, lapse["id"]),
        )
        assert since(transaction, tracker) == (clock, None)


# --- Runs ---


def runs(conn: psycopg.Connection, tracker: UUID) -> list[DictRow]:
    rows = query(conn, b"SELECT * FROM app.abstinence_runs(%s)", tracker)
    # The same count as abstinence_status, always
    current_days, longest_days = status(conn, tracker)[:2]
    assert max((row["days"] for row in rows), default=0) == longest_days
    if rows:
        # The card and the timeline agree. A moment after now is 0 minutes in the runs only
        (now,) = statuses(conn, tracker)
        if now["last_lapse_on"] is None or now["last_lapse_on"] <= today(conn):
            assert rows[0]["started_time"] == now["last_lapse_time"]
            assert rows[0]["minutes"] == now["current_minutes"] or (
                rows[0]["minutes"] == 0 and now["current_minutes"] is None
            )
        assert [row["is_current"] for row in rows] == [True] + [False] * (len(rows) - 1)
        assert rows[0]["days"] == current_days
    return rows


def summary(rows: list[DictRow]) -> list[tuple[date, date | None, int]]:
    return [(row["started_on"], row["ended_on"], row["days"]) for row in rows]


def test_one_run_without_lapses(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]

        assert runs(conn, tracker) == [
            {
                "started_on": now - timedelta(9),
                "started_time": None,
                "started_by": None,
                "ended_on": None,
                "ended_time": None,
                "ended_by": None,
                "days": 10,
                "minutes": None,
                "is_current": True,
                "is_longest": True,
            }
        ]


def test_a_lapse_ends_one_run_and_begins_the_next(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        lapse = log(conn, tracker, now - timedelta(4), lapse_time=time(21, 40))

        current, first = runs(conn, tracker)
        assert summary([current, first]) == [
            (now - timedelta(4), None, 4),
            (now - timedelta(9), now - timedelta(4), 5),
        ]
        assert (current["started_by"], current["started_time"]) == (lapse["id"], time(21, 40))
        assert (first["ended_by"], first["ended_time"]) == (lapse["id"], time(21, 40))
        assert (first["started_by"], first["started_time"], first["minutes"]) == (None,) * 3
        assert (current["is_longest"], first["is_longest"]) == (False, True)


def test_a_lapse_today_leaves_a_current_run_of_0_days(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        set_clock(conn, time(12, 0))
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        log(conn, tracker, now, lapse_time=time(9, 30))

        current, first = runs(conn, tracker)
        assert summary([current, first]) == [(now, None, 0), (now - timedelta(9), now, 9)]
        # From 09:30 to 12:00, whatever the seconds
        assert current["minutes"] == 150
        assert not current["is_longest"]


def test_lapses_on_consecutive_days_leave_no_run_between(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        log(conn, tracker, now - timedelta(5))
        log(conn, tracker, now - timedelta(4))

        assert summary(runs(conn, tracker)) == [
            (now - timedelta(4), None, 4),
            (now - timedelta(9), now - timedelta(5), 4),
        ]


def test_lapses_on_one_day_are_one_boundary(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        day = now - timedelta(4)
        log(conn, tracker, day, lapse_time=time(10, 0))
        unknown = log(conn, tracker, day)
        last = log(conn, tracker, day, lapse_time=time(20, 0))

        current, first = runs(conn, tracker)
        # The unknown time is the first of the day
        assert (first["ended_by"], first["ended_time"]) == (unknown["id"], None)
        assert (current["started_by"], current["started_time"]) == (last["id"], time(20, 0))


def test_minutes_between_two_known_times(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        log(conn, tracker, now - timedelta(6), lapse_time=time(10, 0))
        log(conn, tracker, now - timedelta(3), lapse_time=time(12, 30))
        log(conn, tracker, now - timedelta(1))

        _, middle, between, _ = runs(conn, tracker)
        assert (between["days"], between["minutes"]) == (2, 3 * 24 * 60 + 150)
        # Ended by a lapse of unknown time
        assert (middle["days"], middle["minutes"]) == (1, None)


def test_voiding_merges_runs_and_unvoiding_splits_them(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(9))["id"]
        lapse = log(conn, tracker, now - timedelta(4))
        split = summary(runs(conn, tracker))

        void(conn, lapse["id"])
        assert summary(runs(conn, tracker)) == [(now - timedelta(9), None, 10)]
        unvoid(conn, lapse["id"])
        assert summary(runs(conn, tracker)) == split


def test_ties_are_all_the_longest(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        tracker = create(conn, now - timedelta(8))["id"]
        log(conn, tracker, now - timedelta(4))

        assert [(row["days"], row["is_longest"]) for row in runs(conn, tracker)] == [
            (4, True),
            (4, True),
        ]


def test_runs_ignore_what_is_after_today(transaction: psycopg.Connection, tenants: Tenants) -> None:
    set_user(transaction, tenants.a.id)
    now = today(transaction)
    tracker = create(transaction, now - timedelta(9))["id"]
    lapse = log(transaction, tracker, now - timedelta(4))
    # As after a move west
    transaction.execute(
        "UPDATE app.abstinence_lapses SET lapse_on = current_date + 2 WHERE id = %s",
        (lapse["id"],),
    )
    assert summary(runs(transaction, tracker)) == [(now - timedelta(9), None, 10)]

    transaction.execute(
        "UPDATE app.abstinence_trackers SET started_on = current_date + 1 WHERE id = %s",
        (tracker,),
    )
    assert runs(transaction, tracker) == []


def test_runs_of_an_unknown_tracker(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        assert query(conn, b"SELECT * FROM app.abstinence_runs(%s)", uuid4()) == []


# --- 0011 -> 0012 in-place upgrade ---


@pytest.fixture
def database_at_0011(migrated_db: TestDatabase) -> Iterator[TestDatabase]:
    """Rebuilt from zero up to 0011, with its functions. Restores head after the test."""
    rebuild_database(migrated_db.superuser_url)
    upgrade(migrated_db.owner_url, "0011")
    with psycopg.connect(migrated_db.owner_url) as owner:
        # The files that 0006 applies are those of 0012 by now, with other signatures and
        # columns: dropped first, as CREATE OR REPLACE cannot change them
        owner.execute(
            "DROP FUNCTION app.lapse_check(uuid, date, time), app.lapse_create(uuid, jsonb),"
            " app.lapse_update(uuid, jsonb), app.lapse_void(uuid, text),"
            " app.lapse_unvoid(uuid), app.lapses_list(uuid, boolean)"
        )
        owner.execute(FUNCTIONS_AT_0011.read_bytes())
        # The other files it applies call app.client_id, which only 0020 makes
        owner.execute((API_DIR / "sql/functions/client_id.sql").read_bytes())
    yield migrated_db
    rebuild_database(migrated_db.superuser_url)
    upgrade_to_head(migrated_db.owner_url)


def test_upgrade_from_0011_keeps_lapses_without_a_time(database_at_0011: TestDatabase) -> None:
    db = database_at_0011
    with psycopg.connect(db.owner_url) as owner:
        user = create_user(owner, "existing@example.com")
        set_user(owner, user.id)
        now = today(owner)
        tracker = create(owner, now - timedelta(9))["id"]
        (old,) = query(
            owner,
            b"SELECT * FROM app.lapse_create(%s, %s)",
            tracker,
            payload({"lapse_on": now - timedelta(4)}),
        )
        assert "lapse_time" not in old
    at_0011 = function_definitions(db.owner_url)

    upgrade_to_head(db.owner_url)

    with psycopg.connect(db.owner_url) as owner:
        set_user(owner, user.id)
        assert lapses(owner, tracker) == [{**old, "lapse_time": None}]
        assert summary(runs(owner, tracker)) == [
            (now - timedelta(4), None, 4),
            (now - timedelta(9), now - timedelta(4), 5),
        ]
    upgraded = function_definitions(db.owner_url)
    assert upgraded != at_0011
    rebuild_database(db.superuser_url)
    upgrade_to_head(db.owner_url)
    assert function_definitions(db.owner_url) == upgraded


# --- At the same time ---


MARCH_5, MARCH_9 = date(2026, 3, 5), date(2026, 3, 9)


@pytest.fixture
def voided_lapse(tenants: Tenants) -> tuple[UUID, UUID]:
    """A tracker that started on Mar 1, and its lapse of Mar 5, voided."""
    with tenants.as_user(tenants.a) as conn:
        tracker = create(conn)["id"]
        lapse = log(conn, tracker, MARCH_5)["id"]
        void(conn, lapse)
        return tracker, lapse


def lapse_writer(conn: psycopg.Connection, how: str, tracker: UUID, lapse: UUID) -> object:
    """Gives the tracker a lapse on Mar 5."""
    match how:
        case "create":
            return log(conn, tracker, MARCH_5)
        case "unvoid":
            return unvoid(conn, lapse)
        case _:
            return edit(conn, lapse, lapse_on=MARCH_5)


def prepare(tenants: Tenants, how: str, lapse: UUID) -> None:
    """For an edit: a lapse on Mar 9 that counts, so that it moves to Mar 5."""
    if how == "edit":
        with tenants.as_user(tenants.a) as conn:
            edit(conn, lapse, lapse_on=MARCH_9)
            unvoid(conn, lapse)


@pytest.mark.parametrize("how", ["create", "unvoid", "edit"])
def test_start_waits_for_a_lapse(
    tenants: Tenants, superuser: psycopg.Connection, voided_lapse: tuple[UUID, UUID], how: str
) -> None:
    tracker, lapse = voided_lapse
    prepare(tenants, how, lapse)

    result = race(
        superuser,
        tenants,
        lambda conn: lapse_writer(conn, how, tracker, lapse),
        lambda conn: update(conn, tracker, started_on=date(2026, 3, 6)),
    )

    with raises_code("JL409", "lapse_before_start"):
        result.result()


@pytest.mark.parametrize("how", ["create", "unvoid", "edit"])
def test_lapse_waits_for_a_start(
    tenants: Tenants, superuser: psycopg.Connection, voided_lapse: tuple[UUID, UUID], how: str
) -> None:
    tracker, lapse = voided_lapse
    prepare(tenants, how, lapse)

    result = race(
        superuser,
        tenants,
        lambda conn: update(conn, tracker, started_on=date(2026, 3, 6)),
        lambda conn: lapse_writer(conn, how, tracker, lapse),
    )

    with raises_code("JL409", "lapse_before_start"):
        result.result()


def test_unvoid_waits_for_a_new_date(
    tenants: Tenants, superuser: psycopg.Connection, voided_lapse: tuple[UUID, UUID]
) -> None:
    tracker, lapse = voided_lapse
    with tenants.as_user(tenants.a) as conn:
        update(conn, tracker, started_on=date(2026, 3, 6))

    result = race(
        superuser,
        tenants,
        lambda conn: edit(conn, lapse, lapse_on=MARCH_9),
        lambda conn: unvoid(conn, lapse),
    )

    # Checks the date it un-voids, not the one from before it waited
    assert result.exception() is None
    with tenants.as_user(tenants.a) as conn:
        assert [row["lapse_on"] for row in lapses(conn, tracker)] == [MARCH_9]


def test_edit_waits_for_a_new_date(
    tenants: Tenants, superuser: psycopg.Connection, voided_lapse: tuple[UUID, UUID]
) -> None:
    tracker, lapse = voided_lapse
    with tenants.as_user(tenants.a) as conn:
        update(conn, tracker, started_on=date(2026, 3, 6))

    result = race(
        superuser,
        tenants,
        lambda conn: (edit(conn, lapse, lapse_on=MARCH_9), unvoid(conn, lapse)),
        lambda conn: edit(conn, lapse, lapse_on=MARCH_5),
    )

    # Mar 5 was its date before the wait, so it is a change, which is checked
    with raises_code("JL409", "lapse_before_start"):
        result.result()


# --- Another user ---


@pytest.fixture
def lapse_of_a(tenants: Tenants) -> DictRow:
    with tenants.as_user(tenants.a) as conn:
        return log(conn, create(conn, name="Private")["id"], START, note="Private")


def test_tracker_of_another_user_is_out_of_reach(tenants: Tenants, lapse_of_a: DictRow) -> None:
    tracker = lapse_of_a["tracker_id"]
    with tenants.as_user(tenants.a) as conn:
        before = trackers(conn)
    with tenants.as_user(tenants.b) as conn:
        tomorrow = today(conn) + timedelta(1)
        assert trackers(conn) == statuses(conn, tracker) == []
        assert lapses(conn, tracker) == lapses(conn, tracker, True) == []
        for fields in ({"name": "Stolen"}, {"started_on": tomorrow}, {"started_on": MARCH_9}):
            assert update(conn, tracker, **fields) == []
        for day in (START, date.min, tomorrow):
            assert try_log(conn, tracker, day) == []
        # The same name makes B's own
        assert create(conn, name="Private")["id"] != tracker

    with tenants.as_user(tenants.a) as conn:
        assert trackers(conn) == before
        assert lapses(conn, tracker) == [lapse_of_a]


@pytest.mark.parametrize("voided", [False, True])
def test_lapse_of_another_user_is_out_of_reach(
    tenants: Tenants, lapse_of_a: DictRow, voided: bool
) -> None:
    lapse = lapse_of_a["id"]
    with tenants.as_user(tenants.a) as conn:
        if voided:
            (lapse_of_a,) = void(conn, lapse, "Private")
    with tenants.as_user(tenants.b) as conn:
        assert edit(conn, lapse, note="Stolen") == edit(conn, lapse, lapse_on=date.max) == []
        assert void(conn, lapse, "Stolen") == unvoid(conn, lapse) == []
        assert undo(conn, lapse) is False
    with tenants.as_user(tenants.a) as conn:
        assert lapses(conn, lapse_of_a["tracker_id"], voided) == [lapse_of_a]


def test_expired_undo_of_another_user_is_unknown(
    superuser: psycopg.Connection, tenants: Tenants, lapse_of_a: DictRow
) -> None:
    age(superuser, lapse_of_a["id"], "1 day")

    with tenants.as_user(tenants.b) as conn:
        assert undo(conn, lapse_of_a["id"]) is False


@pytest.mark.parametrize("table", TABLES)
def test_rows_of_another_user_are_hidden_from_the_owner(
    transaction: psycopg.Connection,
    superuser: psycopg.Connection,
    tenants: Tenants,
    lapse_of_a: DictRow,
    table: str,
) -> None:
    rows = on(table, "SELECT * FROM app.__table__ WHERE user_id = %s")
    before = query(superuser, rows, tenants.a.id)
    assert len(before) == 1

    set_user(transaction, tenants.b.id)
    for statement in (
        "SELECT FROM app.__table__",
        "UPDATE app.__table__ SET user_id = user_id",
        "DELETE FROM app.__table__",
    ):
        assert transaction.execute(on(table, statement)).rowcount == 0
    transaction.commit()

    assert query(superuser, rows, tenants.a.id) == before


INSERTS = {
    "abstinence_trackers": (
        "INSERT INTO app.abstinence_trackers (user_id, name, started_on)"
        " VALUES (%(a)s, 'stolen', '2026-03-01')"
    ),
    "abstinence_lapses": (
        "INSERT INTO app.abstinence_lapses (user_id, tracker_id, lapse_on)"
        " VALUES (%(a)s, %(tracker_a)s, '2026-03-01')"
    ),
}


@pytest.mark.parametrize("table", TABLES)
def test_rows_cannot_be_inserted_for_another_user(
    transaction: psycopg.Connection, tenants: Tenants, lapse_of_a: DictRow, table: str
) -> None:
    set_user(transaction, tenants.b.id)
    ids = {"a": tenants.a.id, "tracker_a": lapse_of_a["tracker_id"]}

    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        transaction.execute(INSERTS[table].encode(), ids)


def test_tracker_of_another_user_cannot_be_referenced(
    transaction: psycopg.Connection, tenants: Tenants, lapse_of_a: DictRow
) -> None:
    set_user(transaction, tenants.b.id)
    own = log(transaction, create(transaction)["id"], START)["id"]
    tracker = lapse_of_a["tracker_id"]

    for statement, args in (
        (
            b"INSERT INTO app.abstinence_lapses (tracker_id, lapse_on) VALUES (%s, '2026-03-01')",
            (tracker,),
        ),
        (b"UPDATE app.abstinence_lapses SET tracker_id = %s WHERE id = %s", (tracker, own)),
    ):
        with pytest.raises(ForeignKeyViolation), transaction.transaction():
            transaction.execute(statement, args)


def test_helper_does_not_find_a_tracker_of_another_user(
    transaction: psycopg.Connection, tenants: Tenants, lapse_of_a: DictRow
) -> None:
    set_user(transaction, tenants.b.id)

    for day in (START, date.min, date.max):
        rows = query(
            transaction,
            b"SELECT app.lapse_check(%s, %s, NULL) AS found",
            lapse_of_a["tracker_id"],
            day,
        )
        assert rows == [{"found": False}]


def test_without_a_user_there_is_nothing(api: psycopg.Connection, lapse_of_a: DictRow) -> None:
    tracker, lapse = lapse_of_a["tracker_id"], lapse_of_a["id"]
    assert trackers(api) == statuses(api, tracker) == lapses(api, tracker) == []
    assert update(api, tracker, name="x") == try_log(api, tracker, START) == []
    assert edit(api, lapse, note="x") == void(api, lapse) == unvoid(api, lapse) == []
    assert undo(api, lapse) is False
    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        create(api)
