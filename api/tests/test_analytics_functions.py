from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from conftest import Tenants, raises_code
from metrics import archive, define, query

# 2 March 2026 is a Monday
MONDAY = date(2026, 3, 2)
DAY = timedelta(1)


def metric(conn: psycopg.Connection, kind: str = "number", **fields: object) -> UUID:
    """A new metric without limits."""
    fields = {"key": f"m{uuid4().hex}", "kind": kind, "min": None, "max": None, **fields}
    return define(conn, **fields)["id"]


def log(conn: psycopg.Connection, metric_id: UUID, values: dict[date, object]) -> None:
    for day, value in values.items():
        payload = {"entry_date": day.isoformat(), "metrics": {str(metric_id): value}}
        conn.execute("SELECT app.entry_log(%s)", (Jsonb(payload),))


def write(
    conn: psycopg.Connection, metric_id: UUID, day: date, value: object, at: str | None = None
) -> None:
    """An entry of its own, whatever the date has."""
    payload = {"entry_date": day.isoformat(), "entry_time": at, "metrics": {str(metric_id): value}}
    conn.execute("SELECT app.entry_create(%s)", (Jsonb(payload),))


def kpi(conn: psycopg.Connection, metric_id: UUID, **fields: object) -> UUID:
    payload: dict[str, object] = {
        "metric_id": str(metric_id),
        "period": "week",
        "agg": "avg",
        "target": 4,
        "direction": "higher_is_better",
        **fields,
    }
    (row,) = query(conn, b"SELECT id FROM app.kpi_create(%s)", Jsonb(payload))
    return row["id"]


def today(conn: psycopg.Connection) -> date:
    """The same for the whole transaction, also over midnight."""
    (row,) = query(conn, b"SELECT current_date AS today")
    return row["today"]


def set_time_zone(conn: psycopg.Connection, zone: str) -> None:
    conn.execute("SELECT set_config('TimeZone', %s, true)", (zone,))


def series(
    conn: psycopg.Connection,
    metric_id: UUID,
    bucket: str | None,
    start: date | str | None,
    end: date | str | None,
    agg: str | None = None,
) -> list[tuple[date, Decimal | None, int]]:
    rows = query(
        conn,
        b"SELECT * FROM app.metric_series(%s, %s, %s::date, %s::date, %s)",
        metric_id,
        bucket,
        start,
        end,
        agg,
    )
    return [(row["bucket_start"], row["value"], row["samples"]) for row in rows]


def summary(
    conn: psycopg.Connection, metric_id: UUID, start: date | None, end: date | None
) -> list[DictRow]:
    return query(
        conn, b"SELECT * FROM app.metric_summary(%s, %s::date, %s::date)", metric_id, start, end
    )


def streaks(conn: psycopg.Connection, metric_id: UUID, min_value: object = None) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.metric_streak(%s, %s::numeric)", metric_id, min_value)


def streak(
    conn: psycopg.Connection, metric_id: UUID, min_value: object = None
) -> tuple[int, int, date | None]:
    """current_days, longest_days, last_day"""
    (row,) = streaks(conn, metric_id, min_value)
    return row["current_days"], row["longest_days"], row["last_day"]


def statuses(conn: psycopg.Connection, kpi_id: UUID, at: date | str | None = None) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.kpi_status(%s, %s::date)", kpi_id, at)


def status(conn: psycopg.Connection, kpi_id: UUID, at: date | None = None) -> DictRow:
    (row,) = statuses(conn, kpi_id, at)
    return row


def compares(
    conn: psycopg.Connection,
    metric_id: UUID,
    bucket: str | None,
    at: date | str | None = None,
    agg: str | None = None,
) -> list[DictRow]:
    return query(
        conn,
        b"SELECT * FROM app.period_compare(%s, %s, %s::date, %s)",
        metric_id,
        bucket,
        at,
        agg,
    )


def compare(
    conn: psycopg.Connection,
    metric_id: UUID,
    bucket: str,
    at: date | None = None,
    agg: str | None = None,
) -> DictRow:
    (row,) = compares(conn, metric_id, bucket, at, agg)
    return row


# --- metric_series ---


def test_series_fills_empty_days(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        log(conn, m, {MONDAY - DAY: 9, MONDAY: 1, MONDAY + 2 * DAY: 0, MONDAY + 4 * DAY: 9})

        # The days before and after the range are left out
        assert series(conn, m, "day", MONDAY, MONDAY + 3 * DAY) == [
            (MONDAY, 1, 1),
            (MONDAY + DAY, None, 0),
            (MONDAY + 2 * DAY, 0, 1),
            (MONDAY + 3 * DAY, None, 0),
        ]
        assert series(conn, m, "day", MONDAY, MONDAY) == [(MONDAY, 1, 1)]


def test_series_weeks_start_on_monday(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, default_agg="sum")
        sunday = MONDAY + 6 * DAY
        log(conn, m, {MONDAY: 100, MONDAY + 2 * DAY: 1, sunday: 2, sunday + 15 * DAY: 4})

        # A bucket starts before the range, but holds only values of the range
        assert series(conn, m, "week", MONDAY + DAY, sunday + 15 * DAY) == [
            (MONDAY, 3, 2),
            (MONDAY + 7 * DAY, None, 0),
            (MONDAY + 14 * DAY, None, 0),
            (MONDAY + 21 * DAY, 4, 1),
        ]


def test_series_months(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, default_agg="sum")
        log(
            conn,
            m,
            {date(2025, 12, 31): 1, date(2026, 2, 1): 2, date(2026, 2, 28): 3, date(2026, 3, 1): 4},
        )

        assert series(conn, m, "month", date(2025, 12, 31), date(2026, 2, 28)) == [
            (date(2025, 12, 1), 1, 1),
            (date(2026, 1, 1), None, 0),
            (date(2026, 2, 1), 5, 2),
        ]


@pytest.mark.parametrize("default_agg", ["sum", "avg", "min", "max", "count"])
def test_series_aggregations(tenants: Tenants, default_agg: str) -> None:
    expected = {"sum": 5, "avg": Decimal("1.67"), "min": 1, "max": 2, "count": 3}
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, default_agg=default_agg)
        log(conn, m, {MONDAY: 1, MONDAY + DAY: 2, MONDAY + 2 * DAY: 2})

        assert series(conn, m, "week", MONDAY, MONDAY) == [
            (MONDAY, 1, 1),
        ]
        week = (MONDAY, MONDAY + 13 * DAY)
        for agg, value in [(None, expected[default_agg]), *expected.items()]:
            # Also a count of nothing is null
            assert series(conn, m, "week", *week, agg) == [
                (MONDAY, value, 3),
                (MONDAY + 7 * DAY, None, 0),
            ]


def test_series_range_is_limited(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        last = MONDAY + timedelta(1827)
        assert len(series(conn, m, "day", MONDAY, last)) == 1828

        bad: list[tuple[date | str | None, date | str | None]] = [
            (MONDAY, last + DAY),
            (MONDAY, MONDAY - DAY),
            (None, MONDAY),
            (MONDAY, None),
            ("-infinity", MONDAY),
            (MONDAY, "infinity"),
            ("infinity", "infinity"),
        ]
        for start, end in bad:
            # Before the metric is looked up, so an unknown one answers the same
            for i in (m, uuid4()):
                with raises_code("JL422", "invalid_range"), conn.transaction():
                    series(conn, i, "month", start, end)


@pytest.mark.parametrize("bucket", ["year", "hour", "Day", "", None])
def test_series_rejects_bucket(tenants: Tenants, bucket: str | None) -> None:
    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL422", "invalid_bucket"):
            series(conn, metric(conn), bucket, MONDAY, MONDAY)


@pytest.mark.parametrize("agg", ["median", "AVG", ""])
def test_series_rejects_agg(tenants: Tenants, agg: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL422", "invalid_agg"):
            series(conn, metric(conn), "day", MONDAY, MONDAY, agg)


@pytest.mark.parametrize("bucket", ["day", "week", "month"])
def test_series_when_the_clock_skips_midnight(tenants: Tenants, bucket: str) -> None:
    """In Havana 8 March and 1 November 2026 have no midnight, or two of them."""
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, default_agg="sum")
        log(conn, m, {date(2026, 3, 8): 1, date(2026, 11, 1): 2})
        in_utc = series(conn, m, bucket, date(2026, 3, 1), date(2026, 11, 30))

        set_time_zone(conn, "America/Havana")

        assert series(conn, m, bucket, date(2026, 3, 1), date(2026, 11, 30)) == in_utc
        assert sum(value or 0 for _, value, _ in in_utc) == 3


# --- metric_summary ---


def test_summary(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        # Logged out of order; the first and the last value are outside the range
        log(conn, m, {MONDAY + 3 * DAY: 2, MONDAY: 1, MONDAY + DAY: 2})
        log(conn, m, {MONDAY - DAY: 50, MONDAY + 4 * DAY: -50})

        assert summary(conn, m, MONDAY, MONDAY + 3 * DAY) == [
            {
                "samples": 3,
                "total": 5,
                "avg": Decimal("1.67"),
                "min": 1,
                "max": 2,
                "latest_date": MONDAY + 3 * DAY,
                "latest_value": 2,
            }
        ]


def test_values_of_one_date_are_combined(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        # Not in order; the last one has no time, which is before any other
        for value, at in ((4, "08:00"), (5, "21:40"), (3, "12:00"), (8, None)):
            write(conn, m, MONDAY, value, at)

        assert series(conn, m, "day", MONDAY, MONDAY, "sum") == [(MONDAY, 20, 4)]
        assert series(conn, m, "week", MONDAY, MONDAY, "avg") == [(MONDAY, 5, 4)]
        assert status(conn, kpi(conn, m, agg="sum", target=20), MONDAY)["met"] is True
        (row,) = summary(conn, m, MONDAY - DAY, MONDAY + DAY)
        assert (row["samples"], row["total"]) == (4, 20)
        assert (row["latest_date"], row["latest_value"]) == (MONDAY, 5)
        # A later date wins, also without a time
        write(conn, m, MONDAY + DAY, 1)
        (row,) = summary(conn, m, MONDAY - DAY, MONDAY + DAY)
        assert (row["latest_date"], row["latest_value"]) == (MONDAY + DAY, 1)


def test_summary_of_nothing_is_one_row(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        log(conn, m, {MONDAY: 1})

        (row,) = summary(conn, m, MONDAY + DAY, MONDAY + DAY)
        assert row.pop("samples") == 0
        assert set(row.values()) == {None}
        # Not bounded like a series: the result does not grow
        (row,) = summary(conn, m, date.min, date.max)
        assert row["samples"] == 1


def test_summary_rejects_range(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        for start, end in ((MONDAY, MONDAY - DAY), (None, MONDAY), (MONDAY, None)):
            for i in (m, uuid4()):
                with raises_code("JL422", "invalid_range"), conn.transaction():
                    summary(conn, i, start, end)


# --- metric_streak ---


@pytest.mark.parametrize(
    ("kind", "qualifying", "other"),
    [
        ("boolean", 1, 0),
        ("duration", 1, 0),
        ("number", 0, None),
        ("number", -1.5, None),
        ("integer", 0, None),
        ("scale", 0, None),
    ],
)
def test_streak_by_kind(tenants: Tenants, kind: str, qualifying: object, other: object) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        m = metric(conn, kind)
        # Other is a day in between that does not count; none is a day without a value
        log(conn, m, {now - 4 * DAY: qualifying, now - 3 * DAY: qualifying})
        if other is not None:
            log(conn, m, {now - 2 * DAY: other})
        log(conn, m, {now - DAY: qualifying})

        assert streak(conn, m) == (1, 2, now - DAY)


def test_streak_with_min_value(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        m = metric(conn, "duration")
        log(conn, m, {now - 2 * DAY: 30, now - DAY: 29, now: 31})

        assert streak(conn, m) == (3, 3, now)
        assert streak(conn, m, 30) == (1, 1, now)
        assert streak(conn, m, 29) == (3, 3, now)
        assert streak(conn, m, 32) == (0, 0, None)


def test_streak_min_value_replaces_the_default_of_the_kind(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        done = metric(conn, "boolean")
        log(conn, done, {now - DAY: 0, now: 1})
        assert streak(conn, done) == (1, 1, now)
        assert streak(conn, done, 0) == (2, 2, now)


def test_streak_counts_a_date_once(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, "boolean")
        day = today(conn)
        for ago, values in ((0, [1, 1]), (1, [0, 1, 0]), (2, [1]), (3, [0, 0])):
            for value in values:
                write(conn, m, day - ago * DAY, value)

        assert streak(conn, m) == (3, 3, day)


def test_streak_takes_the_longest_run(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        m = metric(conn)
        for run in ((40, 39), (30, 29, 28, 27), (20, 19, 18), (1, 0)):
            log(conn, m, {now - days * DAY: 1 for days in run})

        assert streak(conn, m) == (2, 4, now)


@pytest.mark.parametrize(("ago", "current"), [(0, 3), (1, 3), (2, 0), (3, 0)])
def test_streak_ends_after_a_missed_day(tenants: Tenants, ago: int, current: int) -> None:
    with tenants.as_user(tenants.a) as conn:
        last = today(conn) - ago * DAY
        m = metric(conn)
        log(conn, m, {last - 2 * DAY: 1, last - DAY: 1, last: 1})

        assert streak(conn, m) == (current, 3, last)


def test_streak_leaves_out_days_to_come(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        now = today(conn)
        m = metric(conn)
        log(conn, m, {now + DAY: 1, now + 2 * DAY: 1})
        assert streak(conn, m) == (0, 0, None)

        log(conn, m, {now - DAY: 1, now: 1})
        assert streak(conn, m) == (2, 2, now)


def test_streak_of_nothing(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        assert streak(conn, metric(conn)) == (0, 0, None)


def test_streak_today_is_in_the_time_zone_of_the_user(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        # 26 hours apart, so the date there is one or two days later
        set_time_zone(conn, "Etc/GMT+12")
        west = today(conn)
        set_time_zone(conn, "Pacific/Kiritimati")
        east = today(conn)
        assert east > west
        m = metric(conn)
        log(conn, m, {west - 2 * DAY: 1, west - DAY: 1})

        assert streak(conn, m) == (0, 2, west - DAY)
        set_time_zone(conn, "Etc/GMT+12")
        assert streak(conn, m) == (2, 2, west - DAY)


# --- kpi_status ---


@pytest.mark.parametrize(
    ("period", "start", "end", "total"),
    [
        ("day", date(2026, 3, 4), date(2026, 3, 4), 1),
        ("week", date(2026, 3, 2), date(2026, 3, 8), 111),
        ("month", date(2026, 3, 1), date(2026, 3, 31), 11111),
    ],
)
def test_status_period(tenants: Tenants, period: str, start: date, end: date, total: int) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        log(
            conn,
            m,
            {
                date(2026, 2, 28): 100000,
                date(2026, 3, 1): 1000,
                date(2026, 3, 2): 10,
                date(2026, 3, 4): 1,
                date(2026, 3, 8): 100,
                date(2026, 3, 31): 10000,
                date(2026, 4, 1): 100000,
            },
        )
        k = kpi(conn, m, period=period, agg="sum", target=total)

        assert status(conn, k, date(2026, 3, 4)) == {
            "kpi_id": k,
            "metric_id": m,
            "period": period,
            "period_start": start,
            "period_end": end,
            "agg": "sum",
            "value": total,
            "samples": {"day": 1, "week": 3, "month": 5}[period],
            "target": total,
            "direction": "higher_is_better",
            "met": True,
            "progress": 1,
        }
        # The same for every day of the period
        assert status(conn, k, start) == status(conn, k, end) == status(conn, k, date(2026, 3, 4))


@pytest.mark.parametrize("period", ["day", "week", "month"])
@pytest.mark.parametrize(
    ("direction", "value", "target", "met", "progress"),
    [
        ("higher_is_better", 3, 4, False, "0.75"),
        ("higher_is_better", 4, 4, True, "1"),
        ("higher_is_better", 6, 4, True, "1.5"),
        ("higher_is_better", 1, 3, False, "0.3333"),
        ("higher_is_better", 0, 4, False, "0"),
        ("higher_is_better", 1, 0, True, None),
        ("lower_is_better", 3, 4, True, "1.3333"),
        ("lower_is_better", 4, 4, True, "1"),
        ("lower_is_better", 8, 4, False, "0.5"),
        ("lower_is_better", 0, 4, True, None),
        ("lower_is_better", -1, 4, True, None),
        ("lower_is_better", 1, 0, False, None),
    ],
)
def test_status_direction(
    tenants: Tenants,
    period: str,
    direction: str,
    value: int,
    target: int,
    met: bool,
    progress: str | None,
) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        log(conn, m, {MONDAY: value})
        k = kpi(conn, m, period=period, direction=direction, target=target)

        row = status(conn, k, MONDAY)
        assert row["met"] is met
        assert row["progress"] == (None if progress is None else Decimal(progress))


@pytest.mark.parametrize("agg", ["sum", "avg", "min", "max", "count"])
@pytest.mark.parametrize("direction", ["higher_is_better", "lower_is_better"])
def test_status_without_values(tenants: Tenants, agg: str, direction: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        k = kpi(conn, metric(conn), agg=agg, direction=direction)

        row = status(conn, k, MONDAY)
        assert row["samples"] == 0
        assert (row["value"], row["met"], row["progress"]) == (None, None, None)


@pytest.mark.parametrize(
    ("agg", "value"), [("sum", 5), ("avg", Decimal("1.67")), ("min", 1), ("max", 2), ("count", 3)]
)
def test_status_uses_the_agg_of_the_kpi(tenants: Tenants, agg: str, value: object) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, default_agg="min" if agg != "min" else "max")
        log(conn, m, {MONDAY: 1, MONDAY + DAY: 2, MONDAY + 2 * DAY: 2})
        # 5/3 is below 1.67, but the value shown is not
        k = kpi(conn, m, agg=agg, target=str(value))

        row = status(conn, k, MONDAY)
        assert (row["value"], row["samples"]) == (value, 3)
        assert (row["met"], row["progress"]) == (True, 1)


def test_status_of_an_archived_metric(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        log(conn, m, {MONDAY: 4})
        k = kpi(conn, m)
        archive(conn, m, True)

        assert status(conn, k, MONDAY)["met"] is True


def test_status_is_for_today_in_the_time_zone_of_the_user(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        k = kpi(conn, m, period="day")
        for zone, value in (("Etc/GMT+12", 1), ("Pacific/Kiritimati", 2)):
            set_time_zone(conn, zone)
            now = today(conn)
            log(conn, m, {now: value})

            row = status(conn, k)
            assert (row["period_start"], row["period_end"]) == (now, now)
            assert row["value"] == value


def test_status_needs_a_finite_day(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        k = kpi(conn, metric(conn))
        for at in ("infinity", "-infinity"):
            with raises_code("JL422", "invalid_range"), conn.transaction():
                statuses(conn, k, at)


# --- period_compare ---


def test_compare_weeks(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, default_agg="sum")
        log(conn, m, {MONDAY - 8 * DAY: 100, MONDAY - 7 * DAY: 3, MONDAY - DAY: 5})
        log(conn, m, {MONDAY: 4, MONDAY + 6 * DAY: 6, MONDAY + 7 * DAY: 100})

        expected = {
            "current_start": MONDAY,
            "current_end": MONDAY + 6 * DAY,
            "current_value": 10,
            "current_samples": 2,
            "previous_start": MONDAY - 7 * DAY,
            "previous_end": MONDAY - DAY,
            "previous_value": 8,
            "previous_samples": 2,
            "delta": 2,
            "pct_change": 25,
        }
        for day in range(7):
            assert compare(conn, m, "week", MONDAY + day * DAY) == expected


def test_compare_months_over_new_year(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, default_agg="avg")
        log(conn, m, {date(2025, 12, 1): 2, date(2025, 12, 31): 4, date(2025, 11, 30): 100})
        log(conn, m, {date(2026, 1, 1): 2, date(2026, 1, 31): 2, date(2026, 2, 1): 100})

        assert compare(conn, m, "month", date(2026, 1, 31)) == {
            "current_start": date(2026, 1, 1),
            "current_end": date(2026, 1, 31),
            "current_value": 2,
            "current_samples": 2,
            "previous_start": date(2025, 12, 1),
            "previous_end": date(2025, 12, 31),
            "previous_value": 3,
            "previous_samples": 2,
            "delta": -1,
            "pct_change": Decimal("-33.33"),
        }


def test_compare_months_of_different_length(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        row = compare(conn, metric(conn), "month", date(2028, 3, 31))

        assert (row["previous_start"], row["previous_end"]) == (
            date(2028, 2, 1),
            date(2028, 2, 29),
        )


@pytest.mark.parametrize(
    ("previous", "current", "delta", "pct"),
    [
        (None, None, None, None),
        (None, 4, None, None),
        (4, None, None, None),
        (0, 4, 4, None),
        (4, 0, -4, -100),
        (-4, 2, 6, 150),
        (-4, -6, -2, -50),
        (3, 3, 0, 0),
    ],
)
def test_compare_change(
    tenants: Tenants,
    previous: int | None,
    current: int | None,
    delta: int | None,
    pct: int | None,
) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        if previous is not None:
            log(conn, m, {MONDAY - DAY: previous})
        if current is not None:
            log(conn, m, {MONDAY: current})

        row = compare(conn, m, "week", MONDAY)
        assert (row["previous_value"], row["current_value"]) == (previous, current)
        assert (row["previous_samples"], row["current_samples"]) == (
            int(previous is not None),
            int(current is not None),
        )
        assert (row["delta"], row["pct_change"]) == (delta, pct)


def test_compare_with_another_agg(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, default_agg="sum")
        log(conn, m, {MONDAY - DAY: 3, MONDAY: 1, MONDAY + DAY: 5})

        assert compare(conn, m, "week", MONDAY)["current_value"] == 6
        for agg, value in (("avg", 3), ("min", 1), ("max", 5), ("count", 2), ("sum", 6)):
            assert compare(conn, m, "week", MONDAY, agg)["current_value"] == value
        with raises_code("JL422", "invalid_agg"):
            compare(conn, m, "week", MONDAY, "median")


@pytest.mark.parametrize("bucket", ["day", "year", "", None])
def test_compare_rejects_bucket(tenants: Tenants, bucket: str | None) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        for i in (m, uuid4()):
            with raises_code("JL422", "invalid_bucket"), conn.transaction():
                compares(conn, i, bucket, MONDAY)


def test_compare_needs_a_finite_day(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        for at in ("infinity", "-infinity"):
            with raises_code("JL422", "invalid_range"), conn.transaction():
                compares(conn, m, "month", at)


@pytest.mark.parametrize("zone", ["Etc/GMT+12", "Pacific/Kiritimati", "America/Havana"])
def test_compare_is_for_today_in_the_time_zone_of_the_user(tenants: Tenants, zone: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        set_time_zone(conn, zone)
        now = today(conn)
        m = metric(conn)
        log(conn, m, {now: 5})

        row = compare(conn, m, "week")
        assert row["current_start"] == now - now.weekday() * DAY
        assert row["current_value"] == 5
        assert row == compare(conn, m, "week", now)


# --- Isolation ---


def rows_of(conn: psycopg.Connection, metric_id: UUID, kpi_id: UUID) -> list[object]:
    """What every analytics function answers."""
    end = MONDAY + 6 * DAY
    return [
        *series(conn, metric_id, "day", MONDAY, end),
        *series(conn, metric_id, "week", MONDAY, end, "sum"),
        *summary(conn, metric_id, date.min, date.max),
        *streaks(conn, metric_id),
        *streaks(conn, metric_id, 0),
        *statuses(conn, kpi_id, MONDAY),
        *statuses(conn, kpi_id),
        *compares(conn, metric_id, "week", MONDAY),
        *compares(conn, metric_id, "month"),
    ]


def test_unknown_ids_return_no_rows(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        assert rows_of(conn, uuid4(), uuid4()) == []


def test_other_user_gets_no_rows(tenants: Tenants, api: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn)
        log(conn, m, {MONDAY: 1, today(conn): 1})
        k = kpi(conn, m)
        before = rows_of(conn, m, k)
        assert before

    with tenants.as_user(tenants.b) as conn:
        assert rows_of(conn, m, k) == []
    assert rows_of(api, m, k) == []

    with tenants.as_user(tenants.a) as conn:
        assert rows_of(conn, m, k) == before


def test_values_of_other_user_are_not_mixed_in(tenants: Tenants) -> None:
    """Both log the same key on the same days."""
    with tenants.as_user(tenants.a) as conn:
        m = metric(conn, key="same")
        log(conn, m, {MONDAY: 1, today(conn): 1})
        k = kpi(conn, m)
        before = rows_of(conn, m, k)

    with tenants.as_user(tenants.b) as conn:
        other = metric(conn, key="same")
        now = today(conn)
        log(conn, other, {MONDAY: 100, MONDAY + DAY: 100, now - DAY: 100, now: 100})
        other_kpi = kpi(conn, other)
        assert summary(conn, other, MONDAY, MONDAY)[0]["total"] == 100
        assert status(conn, other_kpi, MONDAY)["value"] == 100

    with tenants.as_user(tenants.a) as conn:
        assert rows_of(conn, m, k) == before
