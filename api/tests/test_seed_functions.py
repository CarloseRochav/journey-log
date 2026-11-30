"""The owner-only functions of seed-local."""

from collections.abc import Callable
from datetime import date, timedelta
from uuid import UUID

import psycopg
import pytest
from psycopg.errors import InsufficientPrivilege, InvalidParameterValue
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from conftest import Tenants, raises_code
from metrics import WATER, archive, define, query, set_user

START = date(2026, 3, 1)


def metric_upsert(conn: psycopg.Connection, **payload: object) -> DictRow:
    (row,) = query(conn, b"SELECT * FROM app.metric_upsert(%s)", Jsonb(payload))
    return row


def tracker_upsert(conn: psycopg.Connection, **payload: object) -> DictRow:
    (row,) = query(conn, b"SELECT * FROM app.tracker_upsert(%s)", Jsonb(payload))
    return row


def set_timezone(conn: psycopg.Connection, timezone: str) -> None:
    conn.execute("SELECT app.user_set_timezone(%s)", (timezone,))


def metrics(conn: psycopg.Connection) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.metrics_list(true)")


def trackers(conn: psycopg.Connection) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.trackers_list()")


def log_lapse(conn: psycopg.Connection, tracker: UUID, day: date) -> None:
    payload = Jsonb({"lapse_on": day.isoformat()})
    conn.execute("SELECT app.lapse_create(%s, %s)", (tracker, payload))


def log_value(conn: psycopg.Connection, metric: UUID, value: float) -> None:
    payload = Jsonb({"entry_date": "2026-03-01", "metrics": {str(metric): value}})
    conn.execute("SELECT app.entry_log(%s)", (payload,))


def tomorrow(conn: psycopg.Connection) -> str:
    (row,) = query(conn, b"SELECT current_date + 1 AS day")
    return row["day"].isoformat()


@pytest.fixture
def as_a(transaction: psycopg.Connection, tenants: Tenants) -> psycopg.Connection:
    """The owner, acting as user a."""
    set_user(transaction, tenants.a.id)
    return transaction


# --- metric_upsert ---


def test_new_metric(as_a: psycopg.Connection) -> None:
    row = metric_upsert(as_a, **WATER)

    assert row == {**WATER, "id": row["id"], "archived": False, "show_on_dashboard": True}
    assert row in metrics(as_a)


def test_metric_upsert_show_on_dashboard(as_a: psycopg.Connection) -> None:
    row = metric_upsert(as_a, **WATER, show_on_dashboard=False)
    assert row["show_on_dashboard"] is False
    # Absent key preserves value on rerun
    assert metric_upsert(as_a, key="water")["show_on_dashboard"] is False
    assert metric_upsert(as_a, key="water", show_on_dashboard=True)["show_on_dashboard"] is True


@pytest.mark.parametrize(
    ("key", "name"), [("caffeine_craving", "Caffeine craving"), ("x", "X"), ("a_b_c", "A b c")]
)
def test_name_comes_from_the_key(as_a: psycopg.Connection, key: str, name: str) -> None:
    row = metric_upsert(as_a, key=key, kind="scale", default_agg="avg")

    assert row["name"] == name


def test_metric_again_keeps_its_row_and_absent_keys(as_a: psycopg.Connection) -> None:
    metric = define(as_a)
    before = len(metrics(as_a))

    assert metric_upsert(as_a, key="water") == metric
    assert metric_upsert(as_a, key="water", kind="integer", max=30) == {**metric, "max": 30}
    assert len(metrics(as_a)) == before


def test_archived_metric_stays_archived(as_a: psycopg.Connection) -> None:
    metric = define(as_a)
    archive(as_a, metric["id"], True)

    assert metric_upsert(as_a, key="water", max=30) == {**metric, "max": 30, "archived": True}


def test_kind_cannot_change(as_a: psycopg.Connection) -> None:
    define(as_a)

    with raises_code("JL409", "kind_changed"):
        metric_upsert(as_a, **{**WATER, "kind": "number"})


def test_range_cannot_exclude_stored_values(as_a: psycopg.Connection) -> None:
    metric = define(as_a)
    log_value(as_a, metric["id"], 10)

    assert metric_upsert(as_a, key="water", max=10)["max"] == 10
    with raises_code("JL409", "values_out_of_range"):
        metric_upsert(as_a, key="water", max=9)


@pytest.mark.parametrize(
    "changes", [{"min": 21}, {"name": " "}, {"default_agg": "median"}, {"max": "NaN"}]
)
@pytest.mark.parametrize("exists", [False, True])
def test_invalid_metric(as_a: psycopg.Connection, changes: dict[str, object], exists: bool) -> None:
    if exists:
        define(as_a)

    with raises_code("JL422", "invalid_metric"):
        metric_upsert(as_a, **{**WATER, **changes})


@pytest.mark.parametrize("payload", [{}, {"key": None}, [], "water"])
def test_metric_needs_a_key(as_a: psycopg.Connection, payload: object) -> None:
    with raises_code("JL422", "invalid_metric"):
        as_a.execute("SELECT app.metric_upsert(%s)", (Jsonb(payload),))


# --- tracker_upsert ---


def test_new_tracker(as_a: psycopg.Connection) -> None:
    row = tracker_upsert(as_a, name="Caffeine", started_on="2026-03-01")

    assert row == {
        "id": row["id"],
        "name": "Caffeine",
        "started_on": START,
        "active": True,
        "craving_metric_id": None,
    }
    assert trackers(as_a) == [row]


def test_tracker_upsert_craving_metric_key(as_a: psycopg.Connection, tenants: Tenants) -> None:
    with tenants.as_user(tenants.b) as conn:
        define(conn, key="only_b")

    craving = metric_upsert(
        as_a, key="caffeine_craving", kind="scale", min=0, max=5, default_agg="avg"
    )
    row = tracker_upsert(
        as_a, name="Caffeine", started_on="2026-03-01", craving_metric_key="caffeine_craving"
    )
    assert row["craving_metric_id"] == craving["id"]
    # Absent key keeps the link; explicit null clears it
    assert tracker_upsert(as_a, name="Caffeine")["craving_metric_id"] == craving["id"]
    assert (
        tracker_upsert(as_a, name="Caffeine", craving_metric_key=None)["craving_metric_id"] is None
    )

    for missing in ("no_such_metric", "only_b"):
        with raises_code("JL422", "unknown_metric"), as_a.transaction():
            tracker_upsert(as_a, name="Other", started_on="2026-03-01", craving_metric_key=missing)


def test_tracker_again_keeps_its_row_and_absent_keys(as_a: psycopg.Connection) -> None:
    row = tracker_upsert(as_a, name="Caffeine", started_on="2026-03-01", active=False)

    assert tracker_upsert(as_a, name="Caffeine") == row
    moved = tracker_upsert(as_a, name="Caffeine", started_on="2026-02-01")
    assert moved == {**row, "started_on": date(2026, 2, 1)}
    assert trackers(as_a) == [moved]


def test_new_start_keeps_the_lapses(as_a: psycopg.Connection) -> None:
    tracker = tracker_upsert(as_a, name="Caffeine", started_on="2026-03-01")["id"]
    log_lapse(as_a, tracker, START + timedelta(days=5))
    lapses = query(as_a, b"SELECT * FROM app.lapses_list(%s, false)", tracker)
    assert len(lapses) == 1

    tracker_upsert(as_a, name="Caffeine", started_on="2026-03-06")

    assert query(as_a, b"SELECT * FROM app.lapses_list(%s, false)", tracker) == lapses
    with raises_code("JL409", "lapse_before_start"):
        tracker_upsert(as_a, name="Caffeine", started_on="2026-03-07")


@pytest.mark.parametrize("exists", [False, True])
def test_start_cannot_be_in_the_future(as_a: psycopg.Connection, exists: bool) -> None:
    if exists:
        tracker_upsert(as_a, name="Caffeine", started_on="2026-03-01")

    with raises_code("JL422", "date_in_future"):
        tracker_upsert(as_a, name="Caffeine", started_on=tomorrow(as_a))


# --- user_set_timezone ---


def timezones(conn: psycopg.Connection, tenants: Tenants) -> list[str]:
    return [
        query(conn, b"SELECT timezone FROM app.user_get_by_email(%s)", tenant.email)[0]["timezone"]
        for tenant in (tenants.a, tenants.b)
    ]


def test_time_zone_of_the_current_user_only(as_a: psycopg.Connection, tenants: Tenants) -> None:
    set_timezone(as_a, "Asia/Tokyo")

    assert timezones(as_a, tenants) == ["Asia/Tokyo", "Etc/UTC"]


@pytest.mark.parametrize("zone", ["Mars/Olympus", "", "Factory", "localtime", "asia/tokyo", None])
def test_unknown_time_zone(as_a: psycopg.Connection, tenants: Tenants, zone: str | None) -> None:
    with pytest.raises(InvalidParameterValue, match="unknown time zone"), as_a.transaction():
        as_a.execute("SELECT app.user_set_timezone(%s)", (zone,))

    assert timezones(as_a, tenants) == ["Etc/UTC", "Etc/UTC"]


def test_time_zone_needs_a_current_user(transaction: psycopg.Connection, tenants: Tenants) -> None:
    with pytest.raises(InsufficientPrivilege, match="no current user"), transaction.transaction():
        set_timezone(transaction, "Asia/Tokyo")

    assert timezones(transaction, tenants) == ["Etc/UTC", "Etc/UTC"]


def test_time_zone_of_a_deleted_user(transaction: psycopg.Connection) -> None:
    set_user(transaction, UUID(int=1))

    with pytest.raises(InsufficientPrivilege, match="no current user"):
        set_timezone(transaction, "Asia/Tokyo")


# --- Two users ---


def test_rows_of_another_user_are_untouched(tenants: Tenants, owner: psycopg.Connection) -> None:
    with tenants.as_user(tenants.b) as conn:
        define(conn)
        tracker = Jsonb({"name": "Caffeine", "started_on": "2026-03-01"})
        conn.execute("SELECT app.tracker_create(%s)", (tracker,))
        before = metrics(conn), trackers(conn)

    with owner.transaction():
        set_user(owner, tenants.a.id)
        # Another kind: no conflict with the metric of b
        metric = metric_upsert(owner, **{**WATER, "kind": "number", "max": 5})
        tracker = tracker_upsert(owner, name="Caffeine", started_on="2026-02-01", active=False)
        assert metric in metrics(owner)
        assert trackers(owner) == [tracker]

    with tenants.as_user(tenants.b) as conn:
        assert (metrics(conn), trackers(conn)) == before


UPSERTS: list[Callable[[psycopg.Connection], object]] = [
    lambda conn: metric_upsert(conn, **WATER),
    lambda conn: tracker_upsert(conn, name="Caffeine", started_on="2026-03-01"),
]


@pytest.mark.parametrize("upsert", UPSERTS)
def test_upsert_needs_a_current_user(
    owner: psycopg.Connection, upsert: Callable[[psycopg.Connection], object]
) -> None:
    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        upsert(owner)


CALLS: list[Callable[[psycopg.Connection], object]] = [
    *UPSERTS,
    lambda conn: set_timezone(conn, "Asia/Tokyo"),
]


@pytest.mark.parametrize("call", CALLS)
def test_api_cannot_execute(tenants: Tenants, call: Callable[[psycopg.Connection], object]) -> None:
    with (
        tenants.as_user(tenants.a) as conn,
        pytest.raises(InsufficientPrivilege, match="permission denied for function"),
    ):
        call(conn)
