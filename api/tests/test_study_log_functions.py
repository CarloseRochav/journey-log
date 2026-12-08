"""The study log and its stats, spec 07, slice 06: app.study_log, app.study_week_totals and
app.study_streak."""

from datetime import date, timedelta
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from conftest import Tenants, raises_code
from metrics import query, set_user

# 2 March 2026 is a Monday
MONDAY = date(2026, 3, 2)
DAY = timedelta(1)
WEEK = timedelta(7)

SIGNATURES = {
    "app.study_log(date,date)": "TABLE(day date, notes integer, minutes integer)",
    "app.study_week_totals(date,date)": "TABLE(week_start date, notes integer, minutes integer)",
    "app.study_streak()": "TABLE(current_days integer, longest_days integer, last_day date)",
}

Bound = date | str | None


# --- Calls ---


def topic(
    conn: psycopg.Connection, title: str, parent: UUID | None = None, **fields: object
) -> UUID:
    payload: dict[str, object] = {"title": title, **fields}
    if parent is not None:
        payload["parent_id"] = str(parent)
    (row,) = query(conn, b"SELECT * FROM app.study_topic_create(%s)", Jsonb(payload))
    return row["id"]


def archive_topic(conn: psycopg.Connection, topic_id: UUID) -> None:
    assert query(conn, b"SELECT * FROM app.study_topic_archive(%s)", topic_id) != []


def save(conn: psycopg.Connection, topic_id: UUID, day: date, minutes: int | None = None) -> UUID:
    payload: dict[str, object] = {
        "topic_id": str(topic_id),
        "body": f"Studied on {day}",
        "note_date": day.isoformat(),
    }
    if minutes is not None:
        payload["minutes"] = minutes
    (row,) = query(conn, b"SELECT * FROM app.study_note_save(%s)", Jsonb(payload))
    return row["id"]


def trash(conn: psycopg.Connection, note: UUID) -> None:
    assert query(conn, b"SELECT * FROM app.study_note_trash(%s)", note) != []


def log(conn: psycopg.Connection, start: Bound, end: Bound) -> list[tuple[date, int, int]]:
    rows = query(conn, b"SELECT * FROM app.study_log(%s::date, %s::date)", start, end)
    assert all(set(row) == {"day", "notes", "minutes"} for row in rows)
    return [(row["day"], row["notes"], row["minutes"]) for row in rows]


def weeks(conn: psycopg.Connection, start: Bound, end: Bound) -> list[tuple[date, int, int]]:
    rows = query(conn, b"SELECT * FROM app.study_week_totals(%s::date, %s::date)", start, end)
    assert all(set(row) == {"week_start", "notes", "minutes"} for row in rows)
    return [(row["week_start"], row["notes"], row["minutes"]) for row in rows]


def streak(conn: psycopg.Connection) -> tuple[int, int, date | None]:
    """Exactly one row, always."""
    (row,) = query(conn, b"SELECT * FROM app.study_streak()")
    assert set(row) == {"current_days", "longest_days", "last_day"}
    return row["current_days"], row["longest_days"], row["last_day"]


def today(conn: psycopg.Connection) -> date:
    """The same for the whole transaction, also over midnight."""
    (row,) = query(conn, b"SELECT current_date AS today")
    return row["today"]


def set_time_zone(conn: psycopg.Connection, zone: str) -> None:
    conn.execute("SELECT set_config('TimeZone', %s, true)", (zone,))


@pytest.fixture
def conn(transaction: psycopg.Connection, tenants: Tenants) -> psycopg.Connection:
    """The owner as user a, rolled back at the end; FORCE RLS applies to the owner too."""
    set_user(transaction, tenants.a.id)
    return transaction


@pytest.fixture
def net(conn: psycopg.Connection) -> UUID:
    return topic(conn, "Networking")


# --- The functions ---


@pytest.mark.parametrize(("signature", "result"), SIGNATURES.items())
def test_a_definer_open_to_the_api(owner: psycopg.Connection, signature: str, result: str) -> None:
    (row,) = query(
        owner,
        b"SELECT p.prosecdef AS definer, p.proconfig AS config,"
        b" pg_get_function_result(p.oid) AS result,"
        b" has_function_privilege('journey_api', p.oid, 'EXECUTE') AS granted"
        b" FROM pg_proc p WHERE p.oid = %s::regprocedure",
        signature,
    )

    assert row == {
        "definer": True,
        "config": ["search_path=app, pg_temp"],
        "result": result,
        "granted": True,
    }


# --- study_log ---


def test_log_has_a_row_per_day_with_notes_newest_first(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, MONDAY - DAY, 99)  # before the range
    save(conn, net, MONDAY, 30)
    save(conn, net, MONDAY + 3 * DAY, 45)
    save(conn, net, MONDAY + 9 * DAY, 15)
    save(conn, net, MONDAY + 10 * DAY, 99)  # after the range

    assert log(conn, MONDAY, MONDAY + 9 * DAY) == [
        (MONDAY + 9 * DAY, 1, 15),
        (MONDAY + 3 * DAY, 1, 45),
        (MONDAY, 1, 30),
    ]


def test_log_adds_up_the_notes_of_a_day(conn: psycopg.Connection, net: UUID) -> None:
    other = topic(conn, "Algebra")
    save(conn, net, MONDAY, 10)
    save(conn, net, MONDAY, 20)
    save(conn, other, MONDAY, None)

    assert log(conn, MONDAY, MONDAY) == [(MONDAY, 3, 30)]


def test_log_a_day_of_notes_without_minutes_has_0(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, MONDAY)
    save(conn, net, MONDAY)

    assert log(conn, MONDAY, MONDAY + WEEK) == [(MONDAY, 2, 0)]


def test_log_of_nothing(conn: psycopg.Connection) -> None:
    assert log(conn, MONDAY, MONDAY + WEEK) == []


# --- study_week_totals ---


def test_empty_weeks_are_present_with_zero(conn: psycopg.Connection, net: UUID) -> None:
    save(conn, net, MONDAY, 30)
    save(conn, net, MONDAY + 6 * DAY, 10)  # the Sunday of the first week
    save(conn, net, MONDAY + 2 * WEEK + 2 * DAY)

    assert weeks(conn, MONDAY, MONDAY + 4 * WEEK - DAY) == [
        (MONDAY, 2, 40),
        (MONDAY + WEEK, 0, 0),
        (MONDAY + 2 * WEEK, 1, 0),
        (MONDAY + 3 * WEEK, 0, 0),
    ]


def test_weeks_of_nothing_are_all_zero(conn: psycopg.Connection) -> None:
    assert weeks(conn, MONDAY, MONDAY + 2 * WEEK - DAY) == [(MONDAY, 0, 0), (MONDAY + WEEK, 0, 0)]


def test_partial_first_and_last_weeks_count_only_days_in_the_range(
    conn: psycopg.Connection, net: UUID
) -> None:
    wednesday = MONDAY + 2 * DAY
    next_tuesday = MONDAY + 2 * WEEK + DAY
    save(conn, net, MONDAY, 100)  # the first week, before the range
    save(conn, net, wednesday - DAY, 100)
    save(conn, net, wednesday, 10)
    save(conn, net, next_tuesday, 20)
    save(conn, net, next_tuesday + DAY, 100)  # the last week, after the range

    assert weeks(conn, wednesday, next_tuesday) == [
        (MONDAY, 1, 10),
        (MONDAY + WEEK, 0, 0),
        (MONDAY + 2 * WEEK, 1, 20),
    ]


def test_one_day_is_its_iso_week(conn: psycopg.Connection, net: UUID) -> None:
    sunday = MONDAY + 6 * DAY
    save(conn, net, sunday, 5)

    assert weeks(conn, sunday, sunday) == [(MONDAY, 1, 5)]


def test_a_week_across_the_new_year_starts_on_its_monday(
    conn: psycopg.Connection, net: UUID
) -> None:
    # 1 January 2026 is a Thursday, in the week of Monday 29 December 2025
    save(conn, net, date(2025, 12, 31), 5)
    save(conn, net, date(2026, 1, 2), 7)

    assert weeks(conn, date(2026, 1, 1), date(2026, 1, 5)) == [
        (date(2025, 12, 29), 1, 7),
        (date(2026, 1, 5), 0, 0),
    ]


# --- The range of study_log and study_week_totals ---

RANGED = [log, weeks]


def test_the_longest_range(conn: psycopg.Connection, net: UUID) -> None:
    # 1827 days are 261 weeks: the last day is a Monday too
    last = MONDAY + timedelta(1827)
    save(conn, net, MONDAY, 1)
    save(conn, net, last, 2)

    assert log(conn, MONDAY, last) == [(last, 1, 2), (MONDAY, 1, 1)]
    rows = weeks(conn, MONDAY, last)
    assert len(rows) == 262
    assert (rows[0], rows[1], rows[-1]) == ((MONDAY, 1, 1), (MONDAY + WEEK, 0, 0), (last, 1, 2))


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (MONDAY, MONDAY + timedelta(1828)),
        (MONDAY, MONDAY - DAY),
        (None, MONDAY),
        (MONDAY, None),
        (None, None),
        ("-infinity", MONDAY),
        (MONDAY, "infinity"),
        ("infinity", "infinity"),
        ("-infinity", "-infinity"),
    ],
)
def test_an_unusable_range_is_refused(conn: psycopg.Connection, start: Bound, end: Bound) -> None:
    for ranged in RANGED:
        with raises_code("JL422", "invalid_range"), conn.transaction():
            ranged(conn, start, end)


# --- study_streak ---


def test_streak_of_nothing(conn: psycopg.Connection) -> None:
    assert streak(conn) == (0, 0, None)


def test_streak_takes_the_longest_run(conn: psycopg.Connection, net: UUID) -> None:
    now = today(conn)
    for run in ((40, 39), (30, 29, 28, 27), (20, 19, 18), (1, 0)):
        for days in run:
            save(conn, net, now - days * DAY)

    assert streak(conn) == (2, 4, now)


def test_streak_counts_a_day_once(conn: psycopg.Connection, net: UUID) -> None:
    now = today(conn)
    other = topic(conn, "Algebra")
    for _ in range(3):
        save(conn, net, now, 10)
    save(conn, other, now - DAY)

    assert streak(conn) == (2, 2, now)


@pytest.mark.parametrize(("ago", "current"), [(0, 3), (1, 3), (2, 0), (3, 0)])
def test_streak_ends_after_a_missed_day(
    conn: psycopg.Connection, net: UUID, ago: int, current: int
) -> None:
    last = today(conn) - ago * DAY
    for day in (last - 2 * DAY, last - DAY, last):
        save(conn, net, day)

    assert streak(conn) == (current, 3, last)


def test_streak_leaves_out_days_to_come(conn: psycopg.Connection, net: UUID) -> None:
    now = today(conn)
    save(conn, net, now + DAY)
    save(conn, net, now + 2 * DAY)
    assert streak(conn) == (0, 0, None)

    save(conn, net, now - DAY)
    save(conn, net, now)
    assert streak(conn) == (2, 2, now)


def test_streak_today_is_in_the_time_zone_of_the_user(conn: psycopg.Connection, net: UUID) -> None:
    # 26 hours apart, so the date there is one or two days later
    set_time_zone(conn, "Etc/GMT+12")
    west = today(conn)
    set_time_zone(conn, "Pacific/Kiritimati")
    east = today(conn)
    assert east > west
    save(conn, net, west - 2 * DAY)
    save(conn, net, west - DAY)

    assert streak(conn) == (0, 2, west - DAY)
    set_time_zone(conn, "Etc/GMT+12")
    assert streak(conn) == (2, 2, west - DAY)


def test_streak_in_the_east_counts_its_today(conn: psycopg.Connection, net: UUID) -> None:
    """A day that is still to come in the west is today in the east."""
    set_time_zone(conn, "Pacific/Kiritimati")
    east = today(conn)
    save(conn, net, east - DAY)
    save(conn, net, east)

    assert streak(conn) == (2, 2, east)
    set_time_zone(conn, "Etc/GMT+12")
    west = today(conn)
    # One or two days behind: east is to come there, and maybe east - 1 too
    expected = (1, 1, east - DAY) if west == east - DAY else (0, 0, None)
    assert streak(conn) == expected


# --- Which notes count ---


def test_a_trashed_note_counts_nowhere(conn: psycopg.Connection, net: UUID) -> None:
    now = today(conn)
    save(conn, net, MONDAY, 10)
    trash(conn, save(conn, net, MONDAY, 20))
    trash(conn, save(conn, net, MONDAY + WEEK, 30))
    trash(conn, save(conn, net, now))

    assert log(conn, MONDAY, MONDAY + 2 * WEEK - DAY) == [(MONDAY, 1, 10)]
    assert weeks(conn, MONDAY, MONDAY + 2 * WEEK - DAY) == [(MONDAY, 1, 10), (MONDAY + WEEK, 0, 0)]
    # MONDAY is long ago: only the trashed note of today could make a current run
    assert streak(conn) == (0, 1, MONDAY)


def test_a_streak_of_trashed_notes_only_is_nothing(conn: psycopg.Connection, net: UUID) -> None:
    now = today(conn)
    trash(conn, save(conn, net, now))
    trash(conn, save(conn, net, now - DAY))

    assert streak(conn) == (0, 0, None)


def test_a_restored_note_counts_again(conn: psycopg.Connection, net: UUID) -> None:
    note = save(conn, net, MONDAY, 10)
    trash(conn, note)
    assert log(conn, MONDAY, MONDAY) == []

    assert query(conn, b"SELECT * FROM app.study_note_restore(%s)", note) != []

    assert log(conn, MONDAY, MONDAY) == [(MONDAY, 1, 10)]


def test_notes_under_an_archived_topic_count(conn: psycopg.Connection, net: UUID) -> None:
    now = today(conn)
    old = topic(conn, "Old")
    child = topic(conn, "Child", old)
    save(conn, old, MONDAY, 10)
    save(conn, child, MONDAY, 20)
    save(conn, old, now - DAY)
    save(conn, child, now)
    archive_topic(conn, old)

    assert log(conn, MONDAY, MONDAY + WEEK - DAY) == [(MONDAY, 2, 30)]
    assert weeks(conn, MONDAY, MONDAY + WEEK - DAY) == [(MONDAY, 2, 30)]
    assert streak(conn) == (2, 2, now)


# --- Another user ---


@pytest.fixture
def notes_of_a(tenants: Tenants) -> date:
    """Committed, as the API role: a's notes on MONDAY and on today and yesterday."""
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        own = topic(conn, "Private")
        save(conn, own, MONDAY, 50)
        save(conn, own, MONDAY + WEEK, 25)
        save(conn, own, now - DAY)
        save(conn, own, now)
    return now


def test_notes_of_another_user_count_nowhere(tenants: Tenants, notes_of_a: date) -> None:
    now = notes_of_a
    span = (MONDAY, MONDAY + 2 * WEEK - DAY)
    with tenants.as_user(tenants.b) as conn:
        assert log(conn, *span) == []
        assert weeks(conn, *span) == [(MONDAY, 0, 0), (MONDAY + WEEK, 0, 0)]
        assert streak(conn) == (0, 0, None)

        own = topic(conn, "Own")
        save(conn, own, MONDAY, 5)
        save(conn, own, now - 5 * DAY)

        assert log(conn, *span) == [(MONDAY, 1, 5)]
        assert weeks(conn, *span) == [(MONDAY, 1, 5), (MONDAY + WEEK, 0, 0)]
        assert streak(conn) == (0, 1, now - 5 * DAY)

    with tenants.as_user(tenants.a) as conn:
        assert log(conn, *span) == [(MONDAY + WEEK, 1, 25), (MONDAY, 1, 50)]
        assert weeks(conn, *span) == [(MONDAY, 1, 50), (MONDAY + WEEK, 1, 25)]
        assert streak(conn) == (2, 2, now)


def test_without_a_user_there_is_nothing(api: psycopg.Connection, notes_of_a: date) -> None:
    span = (MONDAY, MONDAY + WEEK - DAY)
    assert log(api, *span) == []
    assert weeks(api, *span) == [(MONDAY, 0, 0)]
    assert streak(api) == (0, 0, None)
