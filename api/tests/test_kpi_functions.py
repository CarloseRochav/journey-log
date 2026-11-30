from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from conftest import Tenant, Tenants, TestDatabase, create_user, raises_code
from database import rebuild_database, upgrade, upgrade_to_head
from metrics import archive, define, query, set_user


def create(conn: psycopg.Connection, metric_id: UUID | str, **fields: object) -> DictRow:
    payload: dict[str, object] = {
        "metric_id": str(metric_id),
        "period": "week",
        "agg": "avg",
        "target": 7.5,
        "direction": "higher_is_better",
        **fields,
    }
    (row,) = query(conn, b"SELECT * FROM app.kpi_create(%s)", Jsonb(payload))
    return row


def update(conn: psycopg.Connection, kpi_id: UUID, **fields: object) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.kpi_update(%s, %s)", kpi_id, Jsonb(fields))


def delete(conn: psycopg.Connection, kpi_id: UUID) -> bool:
    (row,) = query(conn, b"SELECT app.kpi_delete(%s) AS deleted", kpi_id)
    return bool(row["deleted"])


def listed(conn: psycopg.Connection) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.kpis_list()")


def metric_id(conn: psycopg.Connection, key: str = "sleep_hours") -> UUID:
    (row,) = query(conn, b"SELECT id FROM app.metrics_list(true) WHERE key = %s", key)
    return UUID(str(row["id"]))


# --- CRUD ---


def test_create_and_list_ordering(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        sleep = metric_id(conn, "sleep_hours")
        mood = metric_id(conn, "mood")

        k_sleep_week = create(conn, sleep, name="Weekly sleep", period="week", target=7.5)
        k_sleep_day = create(conn, sleep, period="day", target=8)
        k_mood = create(conn, mood, name="Stay upbeat", period="month", agg="avg", target=4)

        assert k_sleep_week == {
            "id": k_sleep_week["id"],
            "metric_id": sleep,
            "name": "Weekly sleep",
            "period": "week",
            "agg": "avg",
            "target": Decimal("7.5"),
            "direction": "higher_is_better",
        }
        assert k_sleep_day["name"] == ""
        # Ordered by metric name ("Mood" < "Sleep hours"), then period ("day" < "week")
        assert listed(conn) == [k_mood, k_sleep_day, k_sleep_week]


@pytest.mark.parametrize("period", ["day", "week", "month"])
@pytest.mark.parametrize("agg", ["sum", "avg", "min", "max", "count"])
@pytest.mark.parametrize("direction", ["higher_is_better", "lower_is_better"])
def test_valid_combinations(tenants: Tenants, period: str, agg: str, direction: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        kpi = create(
            conn,
            metric_id(conn),
            period=period,
            agg=agg,
            direction=direction,
            target=0,
        )
        assert (kpi["period"], kpi["agg"], kpi["direction"]) == (period, agg, direction)


def test_update_keeps_metric_and_absent_fields(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        sleep = metric_id(conn, "sleep_hours")
        mood = metric_id(conn, "mood")
        kpi = create(conn, sleep, name="Sleep goal")

        assert update(conn, kpi["id"]) == [kpi]
        # metric_id is never changed even when sent
        assert update(conn, kpi["id"], metric_id=str(mood), target=8) == [
            {**kpi, "target": Decimal("8")}
        ]
        # null clears name to empty string
        assert update(
            conn,
            kpi["id"],
            name=None,
            period="month",
            agg="min",
            direction="lower_is_better",
        ) == [
            {
                **kpi,
                "name": "",
                "period": "month",
                "agg": "min",
                "target": Decimal("8"),
                "direction": "lower_is_better",
            }
        ]
        assert update(conn, uuid4(), name="Missing") == []


def test_delete_removes_kpi_only(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        sleep = metric_id(conn, "sleep_hours")
        kpi = create(conn, sleep)

        assert delete(conn, kpi["id"]) is True
        assert delete(conn, kpi["id"]) is False
        assert delete(conn, uuid4()) is False
        assert listed(conn) == []
        # Metric itself is untouched
        assert metric_id(conn, "sleep_hours") == sleep


# --- Validation ---


def test_unknown_and_archived_metrics_are_rejected(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        water = define(conn)
        archive(conn, water["id"], True)

        for bad in (uuid4(), "not-a-uuid"):
            with raises_code("JL422", "unknown_metric"), conn.transaction():
                create(conn, bad)

        with raises_code("JL422", "metric_archived"), conn.transaction():
            create(conn, water["id"])

        # Archiving a metric after KPI creation keeps the KPI intact
        archive(conn, water["id"], False)
        kpi = create(conn, water["id"], name="Hydration")
        archive(conn, water["id"], True)
        assert listed(conn) == [kpi]
        assert update(conn, kpi["id"], target=10) == [{**kpi, "target": Decimal("10")}]
        assert delete(conn, kpi["id"]) is True


INVALID_FIELDS: list[dict[str, object]] = [
    {"period": "year"},
    {"period": None},
    {"agg": "median"},
    {"agg": None},
    {"direction": "equal"},
    {"direction": None},
    {"target": None},
    {"target": "NaN"},
    {"target": "Infinity"},
    {"target": "-Infinity"},
    {"target": "1e999999"},
    {"target": "high"},
    {"target": True},
]


@pytest.mark.parametrize("changes", INVALID_FIELDS)
def test_invalid_kpi_create_is_rejected(tenants: Tenants, changes: dict[str, object]) -> None:
    with tenants.as_user(tenants.a) as conn:
        sleep = metric_id(conn)
        with raises_code("JL422", "invalid_kpi"), conn.transaction():
            create(conn, sleep, **changes)


@pytest.mark.parametrize("changes", INVALID_FIELDS)
def test_invalid_kpi_update_is_rejected(tenants: Tenants, changes: dict[str, object]) -> None:
    with tenants.as_user(tenants.a) as conn:
        kpi = create(conn, metric_id(conn))
        with raises_code("JL422", "invalid_kpi"), conn.transaction():
            update(conn, kpi["id"], **changes)
        assert listed(conn) == [kpi]


@pytest.mark.parametrize("payload", [{}, {"metric_id": None}, [], "kpi", None])
def test_create_requires_object_and_metric_id(tenants: Tenants, payload: object) -> None:
    with tenants.as_user(tenants.a) as conn, raises_code("JL422", "invalid_kpi"):
        query(conn, b"SELECT * FROM app.kpi_create(%s)", Jsonb(payload))


@pytest.mark.parametrize("payload", [[], "kpi", None])
def test_update_requires_object(tenants: Tenants, payload: object) -> None:
    with tenants.as_user(tenants.a) as conn:
        kpi = create(conn, metric_id(conn))
        with raises_code("JL422", "invalid_kpi"):
            query(conn, b"SELECT * FROM app.kpi_update(%s, %s)", kpi["id"], Jsonb(payload))


def test_create_needs_a_current_user(api: psycopg.Connection, owner: psycopg.Connection) -> None:
    # No tenant set -> metric lookup sees no rows -> fails closed with unknown_metric
    with raises_code("JL422", "unknown_metric"):
        create(api, uuid4())
    # Direct insert without a current user is blocked by FORCE RLS
    with pytest.raises(InsufficientPrivilege, match="row-level security"), owner.transaction():
        owner.execute(
            """
            INSERT INTO app.kpis (metric_id, period, agg, target, direction)
            VALUES (%s, 'week', 'avg', 7, 'higher_is_better')
            """,
            (uuid4(),),
        )


# --- Cross-tenant isolation ---


def test_other_user_cannot_access_or_reference_kpis(
    tenants: Tenants, owner: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric_a = metric_id(conn)
        kpi_a = create(conn, metric_a, name="Private goal")

    with tenants.as_user(tenants.b) as conn:
        assert listed(conn) == []
        assert update(conn, kpi_a["id"], name="Hijacked") == []
        assert delete(conn, kpi_a["id"]) is False
        with raises_code("JL422", "unknown_metric"), conn.transaction():
            create(conn, metric_a)

    # Composite FK blocks cross-tenant references even on direct owner inserts
    with owner.transaction():
        set_user(owner, tenants.b.id)
        with pytest.raises(ForeignKeyViolation), owner.transaction():
            owner.execute(
                """
                INSERT INTO app.kpis (metric_id, period, agg, target, direction)
                VALUES (%s, 'week', 'avg', 7, 'higher_is_better')
                """,
                (metric_a,),
            )
        with pytest.raises(ForeignKeyViolation), owner.transaction():
            owner.execute(
                """
                INSERT INTO app.abstinence_trackers (name, started_on, craving_metric_id)
                VALUES ('CrossTenant', %s, %s)
                """,
                (date(2026, 3, 1), metric_a),
            )

    with tenants.as_user(tenants.a) as conn:
        assert listed(conn) == [kpi_a]


# --- 0007 -> 0008 in-place upgrade ---


@pytest.fixture
def database_at_0007(migrated_db: TestDatabase) -> Iterator[TestDatabase]:
    """Rebuilt from zero up to 0007. Restores head after the test."""
    rebuild_database(migrated_db.superuser_url)
    upgrade(migrated_db.owner_url, "0007")
    yield migrated_db
    rebuild_database(migrated_db.superuser_url)
    upgrade_to_head(migrated_db.owner_url)


def test_upgrade_from_0007_preserves_existing_rows_and_replaces_functions(
    database_at_0007: TestDatabase,
) -> None:
    db = database_at_0007
    with psycopg.connect(db.owner_url, autocommit=True) as owner:
        user = create_user(owner, "existing@example.com")
        # Install the 0007 (pre-0008) function signatures to match an existing database at 0007
        owner.execute(
            """
            DROP FUNCTION app.metrics_list(boolean);
            CREATE FUNCTION app.metrics_list(p_include_archived boolean)
            RETURNS TABLE (
              id uuid, key text, name text, unit text, kind text,
              min numeric, max numeric, default_agg text, archived boolean
            )
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp
            AS $$
              SELECT m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived
              FROM app.metric_definitions m
              WHERE p_include_archived OR NOT m.archived
              ORDER BY m.name, m.key
            $$;
            GRANT EXECUTE ON FUNCTION app.metrics_list(boolean) TO journey_api;

            DROP FUNCTION app.trackers_list();
            CREATE FUNCTION app.trackers_list()
            RETURNS TABLE (id uuid, name text, started_on date, active boolean)
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp
            AS $$
              SELECT t.id, t.name, t.started_on, t.active
              FROM app.abstinence_trackers t
              ORDER BY t.name
            $$;
            GRANT EXECUTE ON FUNCTION app.trackers_list() TO journey_api;
            """
        )
        with owner.transaction():
            set_user(owner, user.id)
            owner.execute(
                """
                INSERT INTO app.metric_definitions (key, name, unit, kind, default_agg)
                VALUES ('reading', 'Reading', 'pages', 'integer', 'sum')
                """
            )
            owner.execute(
                """
                INSERT INTO app.abstinence_trackers (name, started_on)
                VALUES ('Sugar', '2026-03-01')
                """
            )

    upgrade_to_head(db.owner_url)

    tenants = Tenants(user, Tenant(id=uuid4(), email=""), api_url=db.api_url)
    with tenants.as_user(user) as conn:
        metrics = query(conn, b"SELECT * FROM app.metrics_list(true)")
        assert len(metrics) == 8
        assert all(m["show_on_dashboard"] is True for m in metrics)
        (reading,) = [m for m in metrics if m["key"] == "reading"]

        (tracker,) = query(conn, b"SELECT * FROM app.trackers_list()")
        assert (tracker["name"], tracker["craving_metric_id"]) == ("Sugar", None)

        kpi = create(conn, reading["id"], name="Daily reading", period="day", agg="sum", target=20)
        assert listed(conn) == [kpi]
