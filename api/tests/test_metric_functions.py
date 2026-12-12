from collections.abc import Iterator
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from psycopg.errors import InsufficientPrivilege, RaiseException, UndefinedFunction, UniqueViolation
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from client_ids import UNUSABLE_IN_SQL
from conftest import Tenant, Tenants, TestDatabase, create_user, raises_code
from database import rebuild_database, upgrade, upgrade_to_head
from metrics import WATER, archive, define, query, set_user, update

# key: name, unit, kind, min, max, default_agg
STARTERS = {
    "sleep_hours": ("Sleep hours", "hours", "number", 0, 14, "avg"),
    "sleep_quality": ("Sleep quality", "", "scale", 1, 5, "avg"),
    "mood": ("Mood", "", "scale", 1, 5, "avg"),
    "energy": ("Energy", "", "scale", 1, 5, "avg"),
    "exercised": ("Exercised", "", "boolean", 0, 1, "sum"),
    "exercise_minutes": ("Exercise minutes", "minutes", "duration", None, None, "sum"),
    "deep_work_minutes": ("Deep work minutes", "minutes", "duration", None, None, "sum"),
}


def listed(conn: psycopg.Connection, archived: bool | None = True) -> dict[str, DictRow]:
    """The metrics of the current user, by key."""
    rows = query(conn, b"SELECT * FROM app.metrics_list(%s)", archived)
    by_key = {str(row["key"]): row for row in rows}
    assert len(by_key) == len(rows)
    return by_key


def definitions(rows: dict[str, DictRow]) -> dict[str, tuple[object, ...]]:
    columns = ("name", "unit", "kind", "min", "max", "default_agg")
    return {key: tuple(row[column] for column in columns) for key, row in rows.items()}


# --- Starter metrics ---


def test_new_user_has_the_starter_metrics(tenants: Tenants) -> None:
    for tenant in (tenants.a, tenants.b):
        with tenants.as_user(tenant) as conn:
            assert definitions(listed(conn, archived=False)) == STARTERS


@pytest.fixture
def database_at_0003(migrated_db: TestDatabase) -> Iterator[TestDatabase]:
    """Rebuilt from zero up to 0003. The other tests get a complete database back."""
    rebuild_database(migrated_db.superuser_url)
    upgrade(migrated_db.owner_url, "0003")
    yield migrated_db
    rebuild_database(migrated_db.superuser_url)
    upgrade_to_head(migrated_db.owner_url)


def test_migration_gives_existing_users_the_starter_metrics(database_at_0003: TestDatabase) -> None:
    db = database_at_0003
    with psycopg.connect(db.owner_url, autocommit=True) as owner:
        # 0003 applies today's user_create, which calls a function of 0004
        with pytest.raises(UndefinedFunction, match="metrics_seed"):
            create_user(owner, "too-early@example.com")
        users = [
            row[0]
            for row in owner.execute(
                "INSERT INTO app.users (email, password_hash, timezone)"
                " VALUES ('a@example.com', 'x', 'Etc/UTC'), ('b@example.com', 'x', 'Etc/UTC')"
                " RETURNING id"
            ).fetchall()
        ]
        assert owner.execute("SELECT count(*) FROM app.users").fetchone() == (2,)
        # What a database that has had 0003 for a while holds: a user_create without seeding
        owner.execute(
            """
            CREATE OR REPLACE FUNCTION app.user_create(p_payload jsonb) RETURNS uuid
            LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
            AS $$
              INSERT INTO app.users (email, password_hash, timezone)
              VALUES (p_payload->>'email', p_payload->>'password_hash', p_payload->>'timezone')
              RETURNING id
            $$
            """
        )

    upgrade_to_head(db.owner_url)
    with psycopg.connect(db.owner_url, autocommit=True) as owner:
        new = create_user(owner, "new@example.com")

    tenants = Tenants(*(Tenant(id=user, email="") for user in users), api_url=db.api_url)
    for tenant in (tenants.a, tenants.b, new):
        with tenants.as_user(tenant) as conn:
            assert definitions(listed(conn)) == STARTERS


def test_seeding_again_changes_nothing(owner: psycopg.Connection, tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metrics = listed(conn)
        update(conn, metrics["mood"]["id"], name="Feeling", max=10, default_agg="min")
        archive(conn, metrics["energy"]["id"], True)
        before = listed(conn)

    with owner.transaction():
        set_user(owner, tenants.a.id)
        owner.execute("SELECT app.metrics_seed()")

    with tenants.as_user(tenants.a) as conn:
        assert listed(conn) == before


def test_seeding_needs_a_current_user(owner: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        owner.execute("SELECT app.metrics_seed()")


# --- user_create ---


@pytest.fixture
def transaction(migrated_db: TestDatabase, tenants: Tenants) -> Iterator[psycopg.Connection]:
    """The owner on a new connection, in a transaction that is rolled back.

    After tenants, so it ends first: deleting them would wait for its locks.
    """
    with psycopg.connect(migrated_db.owner_url) as conn:
        yield conn
        conn.rollback()


def new_email() -> str:
    return f"metrics-{uuid4()}@example.com"


def test_user_create_keeps_the_current_user(
    transaction: psycopg.Connection, tenants: Tenants
) -> None:
    set_user(transaction, tenants.a.id)

    create_user(transaction, new_email())

    assert transaction.execute("SELECT app.current_user_id()").fetchone() == (tenants.a.id,)


def test_user_create_leaves_no_current_user(transaction: psycopg.Connection) -> None:
    assert transaction.execute("SELECT current_setting('app.user_id', true)").fetchone() == (None,)

    create_user(transaction, new_email())

    assert transaction.execute(
        "SELECT app.current_user_id(), current_setting('app.user_id')"
    ).fetchone() == (None, "")


def test_failed_seeding_leaves_nothing(transaction: psycopg.Connection, tenants: Tenants) -> None:
    set_user(transaction, tenants.a.id)
    # Fails after the metrics were inserted
    transaction.execute(
        """
        CREATE OR REPLACE FUNCTION app.metrics_seed() RETURNS void
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
        AS $$
        BEGIN
          INSERT INTO app.metric_definitions (key, name, kind, default_agg)
          VALUES ('probe', 'Probe', 'number', 'avg');
          RAISE EXCEPTION 'no seed';
        END
        $$
        """
    )
    email = new_email()

    with pytest.raises(RaiseException, match="no seed"), transaction.transaction():
        create_user(transaction, email)

    assert transaction.execute("SELECT app.current_user_id()").fetchone() == (tenants.a.id,)
    assert transaction.execute(
        "SELECT count(*) FROM app.users WHERE email = %s", (email,)
    ).fetchone() == (0,)
    # To see the rows of every user: the superuser cannot see into this transaction
    transaction.execute("ALTER TABLE app.metric_definitions NO FORCE ROW LEVEL SECURITY")
    assert transaction.execute(
        "SELECT count(*) FROM app.metric_definitions WHERE key = 'probe'"
    ).fetchone() == (0,)


def test_duplicate_email_leaves_no_metrics(
    owner: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    count = b"SELECT count(*) FROM app.metric_definitions"
    before = query(superuser, count)

    with pytest.raises(UniqueViolation):
        create_user(owner, tenants.a.email)

    assert query(superuser, count) == before


# --- Definitions ---


def test_define_returns_the_metric(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)

        assert {**metric, "id": None} == {
            **WATER,
            "id": None,
            "archived": False,
            "show_on_dashboard": True,
        }
        assert listed(conn, archived=False)["water"] == metric


def test_show_on_dashboard_can_be_set_and_toggled(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn, show_on_dashboard=False)
        assert metric["show_on_dashboard"] is False
        assert listed(conn)["water"]["show_on_dashboard"] is False

        (updated,) = update(conn, metric["id"], name="Drinking water")
        assert updated["show_on_dashboard"] is False

        (shown,) = update(conn, metric["id"], show_on_dashboard=True)
        assert shown["show_on_dashboard"] is True
        assert archive(conn, metric["id"], True)[0]["show_on_dashboard"] is True


def test_unit_and_range_are_optional(tenants: Tenants) -> None:
    payload = {"key": "pages", "name": "Pages", "kind": "number", "default_agg": "max"}
    with tenants.as_user(tenants.a) as conn:
        (metric,) = query(conn, b"SELECT * FROM app.metric_define(%s)", Jsonb(payload))

    assert (metric["unit"], metric["min"], metric["max"]) == ("", None, None)


def test_define_needs_a_current_user(api: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        define(api)


def test_key_is_unique_per_user(tenants: Tenants) -> None:
    for tenant in (tenants.a, tenants.b):
        with tenants.as_user(tenant) as conn:
            define(conn)

    with tenants.as_user(tenants.a) as conn, raises_code("JL409", "key_exists"):
        define(conn, name="Other")


def test_key_of_an_archived_metric_is_taken(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        archive(conn, define(conn)["id"], True)
        with raises_code("JL409", "key_exists"):
            define(conn)


@pytest.mark.parametrize("kind", ["number", "integer", "boolean", "scale", "duration"])
@pytest.mark.parametrize("agg", ["sum", "avg", "min", "max", "count"])
def test_known_kinds_and_aggregations(tenants: Tenants, kind: str, agg: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn, kind=kind, default_agg=agg)

    assert (metric["kind"], metric["default_agg"]) == (kind, agg)


def test_min_can_equal_max(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn, min=1.5, max=1.5)

    assert (metric["min"], metric["max"]) == (Decimal("1.5"), Decimal("1.5"))


INVALID_EDITS: list[dict[str, object]] = [
    {"name": None},
    {"name": ""},
    {"name": " \t"},
    {"default_agg": "median"},
    {"default_agg": None},
    {"min": 21},
    {"max": -1},
    {"min": "NaN"},
    {"max": "NaN"},
    {"min": "-Infinity"},
    {"max": "Infinity"},
    {"min": "1e999999"},
    {"min": "low"},
    {"max": True},
    {"show_on_dashboard": None},
    {"show_on_dashboard": "maybe"},
]


@pytest.mark.parametrize(
    "changes",
    [
        *INVALID_EDITS,
        {"kind": "text"},
        {"kind": "Number"},
        {"kind": None},
        {"key": None},
        {"key": ""},
        {"key": "Water"},
        {"key": "1st"},
        {"key": "wa ter"},
        {"key": "water\n"},
        {"key": "a" * 64},
    ],
)
def test_invalid_definition_is_rejected(tenants: Tenants, changes: dict[str, object]) -> None:
    with tenants.as_user(tenants.a) as conn, raises_code("JL422", "invalid_metric"):
        define(conn, **changes)


@pytest.mark.parametrize("changes", INVALID_EDITS)
def test_invalid_update_is_rejected(tenants: Tenants, changes: dict[str, object]) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)

        with raises_code("JL422", "invalid_metric"), conn.transaction():
            update(conn, metric["id"], **changes)

        assert listed(conn)["water"] == metric


@pytest.mark.parametrize("payload", [[], "x", None])
def test_definition_must_be_an_object(tenants: Tenants, payload: object) -> None:
    with tenants.as_user(tenants.a) as conn, raises_code("JL422", "invalid_metric"):
        query(conn, b"SELECT * FROM app.metric_define(%s)", Jsonb(payload))


def test_update_changes_what_it_is_given(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)
        changes = {"name": "Tea", "unit": "cups", "min": 1, "max": 9, "default_agg": "avg"}

        assert update(conn, metric["id"], **changes) == [{**metric, **changes}]
        assert listed(conn)["water"] == {**metric, **changes}

        assert update(conn, metric["id"], name="Juice") == [{**metric, **changes, "name": "Juice"}]
        assert update(conn, metric["id"]) == [{**metric, **changes, "name": "Juice"}]


def test_update_clears_unit_and_range(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)

        (updated,) = update(conn, metric["id"], unit=None, min=None, max=None)

    assert updated == {**metric, "unit": "", "min": None, "max": None}


def test_update_changes_only_that_metric(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)
        others = listed(conn)
        del others["water"]

        update(conn, metric["id"], name="Tea")
        archive(conn, metric["id"], True)

        after = listed(conn)
        del after["water"]
        assert after == others


def test_key_kind_id_and_archived_do_not_change(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)

        updated = update(
            conn, metric["id"], key="tea", kind="number", id=str(uuid4()), archived=True
        )

        assert updated == [metric]
        assert listed(conn)["water"] == metric


def test_archived_metric_is_hidden_until_restored(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)

        assert archive(conn, metric["id"], True) == [{**metric, "archived": True}]
        for archived in (False, None):
            assert listed(conn, archived) == {
                key: row for key, row in listed(conn).items() if key != "water"
            }
        assert listed(conn)["water"] == {**metric, "archived": True}

        assert archive(conn, metric["id"], False) == [metric]
        assert listed(conn, archived=False)["water"] == metric


# --- Client ids ---


def test_client_id_is_kept_and_a_replay_returns_the_stored_row(tenants: Tenants) -> None:
    client_id = uuid4()
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn, id=str(client_id))
        assert metric["id"] == client_id

        # The same payload, whose key it holds itself; another one; one that is refused
        for changes in ({}, {"key": "other", "name": "Other"}, {"min": 5, "max": 4}):
            assert define(conn, id=str(client_id), **changes) == metric
        archive(conn, client_id, True)
        assert define(conn, id=str(client_id)) == {**metric, "archived": True}

        assert "other" not in listed(conn)
        assert listed(conn)["water"] == {**metric, "archived": True}


@pytest.mark.parametrize("value", UNUSABLE_IN_SQL)
def test_unusable_client_id_is_refused(tenants: Tenants, value: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL422", "invalid_id"), conn.transaction():
            define(conn, id=value)
        assert "water" not in listed(conn)


def test_client_id_helper_reads_the_id_of_a_payload(owner: psycopg.Connection) -> None:
    client_id = uuid4()
    (row,) = query(
        owner,
        b"SELECT app.client_id(%s) AS id, app.client_id(%s, 'new_id') AS new_id,"
        b" has_function_privilege('journey_api', 'app.client_id(jsonb, text)', 'EXECUTE')"
        b" AS granted",
        Jsonb({"id": str(client_id)}),
        Jsonb({"id": str(uuid4()), "new_id": str(client_id)}),
    )
    assert row == {"id": client_id, "new_id": client_id, "granted": False}

    for value in UNUSABLE_IN_SQL:
        with raises_code("JL422", "invalid_id"):
            owner.execute("SELECT app.client_id(%s)", (Jsonb({"id": value}),))


def test_api_cannot_call_the_client_id_helper(api: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege):
        api.execute("SELECT app.client_id(%s)", (Jsonb({"id": str(uuid4())}),))


def test_metrics_are_listed_by_name(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        define(conn, key="zz", name="Aa")
        define(conn, key="aa", name="Zz")

        keys = list(listed(conn))

    assert (keys[0], keys[-1]) == ("zz", "aa")


# --- Isolation ---


def test_unknown_metric_returns_no_row(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        assert update(conn, uuid4(), name="X") == []
        assert archive(conn, uuid4(), True) == []


def test_metric_of_another_user_is_out_of_reach(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)
        before = listed(conn)

    with tenants.as_user(tenants.b) as conn:
        assert "water" not in listed(conn)
        assert {row["id"] for row in before.values()}.isdisjoint(
            row["id"] for row in listed(conn).values()
        )
        assert update(conn, metric["id"], name="Stolen") == []
        assert update(conn, metric["id"], min=5, max=1) == []
        assert archive(conn, metric["id"], True) == []

    with tenants.as_user(tenants.a) as conn:
        assert listed(conn) == before


def test_without_a_user_there_are_no_metrics(api: psycopg.Connection, tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = define(conn)

    assert listed(api) == {}
    assert update(api, metric["id"], name="Stolen") == []
    assert archive(api, metric["id"], True) == []


def test_metrics_go_with_their_user(
    owner: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    gone = create_user(owner, new_email())
    count = b"SELECT count(*) AS n FROM app.metric_definitions WHERE user_id = %s"
    assert query(superuser, count, gone.id) == [{"n": len(STARTERS)}]

    owner.execute("DELETE FROM app.users WHERE id = %s", (gone.id,))

    assert query(superuser, count, gone.id) == [{"n": 0}]
    assert query(superuser, count, tenants.a.id) == [{"n": len(STARTERS)}]
