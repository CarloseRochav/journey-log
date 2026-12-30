from collections.abc import Generator, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from client_ids import UNUSABLE_IN_SQL
from concurrency import race
from conftest import Tenant, Tenants, TestDatabase, create_user, raises_code
from database import TEST_DATABASE, rebuild_database, upgrade, upgrade_to_head
from metrics import archive, define, on, query, set_user, update

# An entry can be changed only on its own date: today, in the time zone of the server
DAY = datetime.now(UTC).date()
TABLES = ["entries", "tags", "entry_tags", "entry_metrics", "entry_revisions"]


def create(conn: psycopg.Connection, day: date = DAY, **payload: object) -> DictRow:
    payload = {"entry_date": day.isoformat(), **payload}
    (row,) = query(conn, b"SELECT * FROM app.entry_create(%s)", Jsonb(payload))
    return row


def replace(
    conn: psycopg.Connection, entry: UUID, day: date = DAY, **payload: object
) -> list[DictRow]:
    payload = {"entry_date": day.isoformat(), **payload}
    return query(conn, b"SELECT * FROM app.entry_update(%s, %s)", entry, Jsonb(payload))


def get(conn: psycopg.Connection, entry: UUID) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.entry_get(%s)", entry)


def delete(conn: psycopg.Connection, entry: UUID) -> bool:
    (row,) = query(conn, b"SELECT app.entry_delete(%s) AS deleted", entry)
    return row["deleted"]


def set_values(
    conn: psycopg.Connection, entry: UUID, values: Mapping[UUID, object]
) -> list[DictRow]:
    """Through app.entry_update, with the stored text: the API has no call for the values alone."""
    stored: DictRow = next(iter(get(conn, entry)), {"entry_date": DAY})
    texts = {key: stored[key] for key in ("title", "body", "tags") if key in stored}
    metrics = {str(metric): value for metric, value in values.items()}
    return replace(conn, entry, stored["entry_date"], **texts, metrics=metrics)


def log(conn: psycopg.Connection, values: Mapping[UUID, object], day: date = DAY) -> DictRow:
    metrics = {str(metric): value for metric, value in values.items()}
    payload = {"entry_date": day.isoformat(), "metrics": metrics}
    (row,) = query(conn, b"SELECT * FROM app.entry_log(%s)", Jsonb(payload))
    return row


def listed(
    conn: psycopg.Connection,
    start: date | None = None,
    end: date | None = None,
    tag: str | None = None,
    cursor: DictRow | None = None,
    limit: int | None = None,
) -> list[DictRow]:
    """The cursor is the last row of the page before."""
    keys = ("entry_date", "entry_time", "id")
    return query(
        conn,
        b"SELECT * FROM app.entries_list(%s, %s, %s, %s, %s)",
        start,
        end,
        tag,
        cursor and Jsonb({key: cursor[key] and str(cursor[key]) for key in keys}),
        limit,
    )


def day_log(conn: psycopg.Connection, day: date = DAY) -> list[DictRow]:
    return query(conn, b"SELECT * FROM app.entry_log_get(%s)", day)


def revisions(conn: psycopg.Connection, entry: UUID) -> list[object]:
    """What each save changed, newest first."""
    rows = query(conn, b"SELECT * FROM app.entry_revisions_list(%s)", entry)
    return [row["changes"] for row in rows]


def tags(conn: psycopg.Connection) -> list[str]:
    return [row["name"] for row in query(conn, b"SELECT * FROM app.tags_list()")]


def new_metric(conn: psycopg.Connection, kind: str = "number", **changes: object) -> UUID:
    """Without a range, unless the changes give one."""
    key = f"m{uuid4().hex}"
    return define(conn, **{"key": key, "kind": kind, "min": None, "max": None, **changes})["id"]


def values(conn: psycopg.Connection, entry: UUID) -> dict[UUID, object]:
    (row,) = get(conn, entry)
    return {UUID(metric): value for metric, value in row["metrics"].items()}


# --- Entries ---


def test_create_returns_the_entry(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn, title="Day", body="One\n\nTwo", tags=["work", "health"])

        assert {**entry, "id": None, "created_at": None, "updated_at": None} == {
            "id": None,
            "entry_date": DAY,
            "entry_time": None,
            "title": "Day",
            "body": "One\n\nTwo",
            "tags": ["health", "work"],
            "metrics": {},
            "created_at": None,
            "updated_at": None,
        }
        assert entry["created_at"] == entry["updated_at"]
        assert get(conn, entry["id"]) == [entry]


@pytest.mark.parametrize("payload", [{}, {"title": None, "body": None, "tags": None}])
def test_title_body_and_tags_are_optional(tenants: Tenants, payload: dict[str, None]) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn, DAY, **payload)

    assert (entry["title"], entry["body"], entry["tags"]) == ("", "", [])


def test_a_date_can_have_several_entries(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        first = create(conn, title="First", entry_time="08:05", metrics={str(metric): 1})
        # Also at the same time
        second = create(conn, title="Second", entry_time="08:05", metrics={str(metric): 2})

        assert get(conn, first["id"]) == [first]
        assert get(conn, second["id"]) == [second]
        assert len(listed(conn)) == 2
        assert delete(conn, first["id"]) is True
        assert get(conn, second["id"]) == [second]


def test_infinite_date_is_rejected(tenants: Tenants) -> None:
    for day in ("infinity", "-infinity"):
        with tenants.as_user(tenants.a) as conn, pytest.raises(CheckViolation):
            query(conn, b"SELECT * FROM app.entry_create(%s)", Jsonb({"entry_date": day}))


def test_update_replaces_all_but_values(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        entry = create(conn, title="Old", body="Old", tags=["old", "kept"])
        other = create(conn, DAY - timedelta(1), title="Other", tags=["old"])
        set_values(conn, entry["id"], {metric: 1.5})
        conn.commit()
        set_user(conn, tenants.a.id)

        (changed,) = replace(conn, entry["id"], title="New", body="New", tags=["kept", "new"])

        assert changed == {
            **entry,
            "title": "New",
            "body": "New",
            "tags": ["kept", "new"],
            "metrics": {str(metric): 1.5},
            "updated_at": changed["updated_at"],
        }
        assert changed["updated_at"] > entry["updated_at"]
        assert get(conn, entry["id"]) == [changed]

        (emptied,) = replace(conn, entry["id"])
        assert (emptied["title"], emptied["body"], emptied["tags"]) == ("", "", [])
        assert get(conn, other["id"]) == [other]


def test_values_count_as_an_update(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        entry = create(conn)
    with tenants.as_user(tenants.a) as conn:
        (after,) = set_values(conn, entry["id"], {metric: 1})

    assert after["created_at"] == entry["created_at"]
    assert after["updated_at"] > entry["updated_at"]


def test_unknown_entry(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        assert get(conn, uuid4()) == []
        assert replace(conn, uuid4(), title="X", tags=["lost"]) == []
        assert set_values(conn, uuid4(), {metric: 1}) == []
        assert delete(conn, uuid4()) is False
        assert query(conn, b"SELECT * FROM app.entries_list(NULL, NULL, NULL, NULL, NULL)") == []


def test_delete_takes_links_and_values_only(
    tenants: Tenants, superuser: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        entry = create(conn, tags=["shared", "lonely"])
        other = create(conn, DAY + timedelta(1), tags=["shared"], metrics={str(metric): 2})
        set_values(conn, entry["id"], {metric: 1})

        assert delete(conn, entry["id"]) is True
        assert delete(conn, entry["id"]) is False

        assert get(conn, entry["id"]) == []
        assert get(conn, other["id"]) == [other]
        assert values(conn, other["id"]) == {metric: 2}
        assert tags(conn) == ["shared"]
        metrics = query(conn, b"SELECT id FROM app.metrics_list(false)")
        assert metric in [row["id"] for row in metrics]

    for table in (b"entry_tags", b"entry_metrics"):
        rows = query(superuser, b"SELECT entry_id FROM app." + table)
        assert entry["id"] not in [row["entry_id"] for row in rows]
    names = query(superuser, b"SELECT name FROM app.tags WHERE user_id = %s", tenants.a.id)
    assert {row["name"] for row in names} == {"shared", "lonely"}


def test_everything_goes_with_its_user(
    owner: psycopg.Connection, superuser: psycopg.Connection, tenants: Tenants
) -> None:
    gone = create_user(owner, f"entries-{uuid4()}@example.com")
    for tenant in (gone, tenants.a):
        with tenants.as_user(tenant) as conn:
            entry = create(conn, tags=["work"])
            set_values(conn, entry["id"], {new_metric(conn): 1})

    owner.execute("DELETE FROM app.users WHERE id = %s", (gone.id,))

    for table in TABLES:
        count = on(table, "SELECT count(*) AS n FROM app.__table__ WHERE user_id = %s")
        assert query(superuser, count, gone.id) == [{"n": 0}]
        assert query(superuser, count, tenants.a.id) == [{"n": 1}]


# --- Time and the date of an entry (spec 13) ---


@contextmanager
def in_zone(tenants: Tenants, zone: str) -> Generator[psycopg.Connection]:
    """As the API does it for a user of this time zone."""
    with tenants.as_user(tenants.a) as conn:
        conn.execute("SELECT set_config('TimeZone', %s, true)", (zone,))
        yield conn


def today(conn: psycopg.Connection) -> date:
    (row,) = query(conn, b"SELECT current_date AS today")
    return row["today"]


def test_time_is_kept_unless_given(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn, entry_time="21:40", title="Day")
        assert entry["entry_time"] == time(21, 40)

        (kept,) = replace(conn, entry["id"])
        assert kept["entry_time"] == time(21, 40)
        (changed,) = replace(conn, entry["id"], entry_time="08:05")
        assert changed["entry_time"] == time(8, 5)
        (cleared,) = replace(conn, entry["id"], entry_time=None)
        assert cleared["entry_time"] is None


def test_log_gives_the_time_only_to_a_new_entry_of_today(tenants: Tenants) -> None:
    with in_zone(tenants, "Asia/Kathmandu") as conn:
        (now,) = query(conn, b"SELECT date_trunc('minute', localtimestamp)::time AS time")
        entry = log(conn, {}, today(conn))
        assert entry["entry_time"] == now["time"]
        assert log(conn, {}, today(conn) - timedelta(1))["entry_time"] is None
        replace(conn, entry["id"], today(conn), entry_time="00:01")
        assert log(conn, {}, today(conn))["entry_time"] == time(0, 1)


@pytest.mark.parametrize("offset", [-1, 1])
def test_entry_of_another_date_is_locked(tenants: Tenants, offset: int) -> None:
    day = DAY + timedelta(offset)
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        entry = create(conn, day, title="Day", tags=["kept"], metrics={str(metric): 1})
        logged = log(conn, {metric: 1}, day)

        # Also when the change moves it to today
        for target in (day, DAY):
            with raises_code("JL409", "entry_locked"), conn.transaction():
                replace(conn, entry["id"], target, title="New")
        for values_ in ({metric: 2}, {}):
            with raises_code("JL409", "entry_locked"), conn.transaction():
                log(conn, values_, day)

        assert get(conn, entry["id"]) == [entry]
        assert day_log(conn, day) == [logged]
        assert len(listed(conn)) == 2
        assert delete(conn, entry["id"]) is True
        assert delete(conn, logged["id"]) is True


def test_replay_of_a_create_is_not_locked(tenants: Tenants) -> None:
    """A retry that arrives after midnight gets the stored entry, unchanged."""
    client_id = str(uuid4())
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn, DAY - timedelta(1), id=client_id, title="First")
        assert create(conn, DAY - timedelta(1), id=client_id, title="Second") == entry


def test_date_cannot_change(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn, title="Day")
        for payload in ({"entry_date": (DAY + timedelta(1)).isoformat()}, {"entry_date": None}, {}):
            with raises_code("JL409", "entry_locked"), conn.transaction():
                query(
                    conn,
                    b"SELECT * FROM app.entry_update(%s, %s)",
                    entry["id"],
                    Jsonb({**payload, "title": "Moved"}),
                )
        assert get(conn, entry["id"]) == [entry]


# 26 hours apart: their dates always differ. The day of the first is still to come in the second,
# then over in it
@pytest.mark.parametrize(
    ("here", "there"), [("Etc/GMT-14", "Etc/GMT+12"), ("Etc/GMT+12", "Etc/GMT-14")]
)
def test_lock_follows_the_time_zone(tenants: Tenants, here: str, there: str) -> None:
    with in_zone(tenants, here) as conn:
        entry = log(conn, {}, today(conn))
        day = entry["entry_date"]
        assert len(replace(conn, entry["id"], day, title="Here")) == 1
        log(conn, {}, day)
    with in_zone(tenants, there) as conn:
        assert today(conn) != day
        with raises_code("JL409", "entry_locked"), conn.transaction():
            replace(conn, entry["id"], day, title="There")
        with raises_code("JL409", "entry_locked"), conn.transaction():
            log(conn, {}, day)


def test_wrong_value_in_a_change_saves_nothing(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn, "scale", min=1, max=5)
        entry = create(conn, title="Old", tags=["old"], metrics={str(metric): 1})
        with raises_code("JL422", "invalid_value"), conn.transaction():
            replace(conn, entry["id"], title="New", tags=["new"], metrics={str(metric): 6})

        assert get(conn, entry["id"]) == [entry]


def test_api_cannot_set_values_alone(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn)["id"]
        with pytest.raises(InsufficientPrivilege):
            query(conn, b"SELECT * FROM app.entry_metrics_set(%s, '{}')", entry)


@pytest.fixture
def database_at_0020(migrated_db: TestDatabase) -> Iterator[TestDatabase]:
    """Rebuilt from zero up to 0020. The other tests get a complete database back."""
    rebuild_database(migrated_db.superuser_url)
    upgrade(migrated_db.owner_url, "0020")
    yield migrated_db
    rebuild_database(migrated_db.superuser_url)
    upgrade_to_head(migrated_db.owner_url)


def test_migration_gives_the_time_of_creation(database_at_0020: TestDatabase) -> None:
    db = database_at_0020
    # 23:30:45 on Feb 28 in UTC: 05:15:45 on Mar 1 in Kathmandu, 18:30:45 on Feb 28 in Lima
    created = datetime(2026, 2, 28, 23, 30, 45, tzinfo=UTC)
    february, march = date(2026, 2, 28), date(2026, 3, 1)
    with psycopg.connect(db.owner_url, autocommit=True) as owner:
        kathmandu = create_user(owner, "a@example.com", timezone="Asia/Kathmandu")
        lima = create_user(owner, "b@example.com", timezone="America/Lima")
    with psycopg.connect(db.superuser_url, dbname=TEST_DATABASE) as superuser:
        for tenant in (kathmandu, lima):
            for day in (february, march):
                superuser.execute(
                    "INSERT INTO app.entries (user_id, entry_date, created_at) VALUES (%s, %s, %s)",
                    (tenant.id, day, created),
                )

    upgrade_to_head(db.owner_url)

    tenants = Tenants(kathmandu, lima, db.api_url)
    for tenant, expected in (
        (kathmandu, {march: time(5, 15), february: None}),
        (lima, {march: None, february: time(18, 30)}),
    ):
        with tenants.as_user(tenant) as conn:
            stored = listed(conn)
            assert {row["entry_date"]: row["entry_time"] for row in stored} == expected
            # The one entry that a date had is quick log's (migration 0022); a new one is not
            for row in stored:
                create(conn, row["entry_date"])
                assert [found["id"] for found in day_log(conn, row["entry_date"])] == [row["id"]]
        with tenants.as_user(tenant) as conn, pytest.raises(InsufficientPrivilege):
            query(conn, b"SELECT * FROM app.entry_metrics_set(%s, '{}')", uuid4())


# --- Client ids ---


def test_create_sets_the_values_it_is_given(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn, "integer", min=0, max=5)
        entry = create(conn, metrics={str(metric): 2})

        assert entry["metrics"] == {str(metric): 2}
        assert values(conn, entry["id"]) == {metric: 2}
        for wrong, code in (
            ({str(metric): 6}, "invalid_value"),
            ({str(uuid4()): 1}, "unknown_metric"),
        ):
            with raises_code("JL422", code), conn.transaction():
                create(conn, DAY + timedelta(1), metrics=wrong)
        assert len(listed(conn)) == 1


def test_client_id_is_kept_and_a_replay_returns_the_stored_row(tenants: Tenants) -> None:
    client_id = uuid4()
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn, "integer", min=0, max=5)
        first: dict[str, object] = {
            "title": "First",
            "tags": ["first"],
            "metrics": {str(metric): 1},
        }
        entry = create(
            conn, id=str(client_id), title="First", tags=["first"], metrics=first["metrics"]
        )
        assert (entry["id"], values(conn, client_id)) == (client_id, {metric: 1})

        # The same payload, on the date it holds itself; other text and values; a refused value
        for day, payload in (
            (DAY, first),
            (DAY, {"title": "Second", "tags": ["second"], "metrics": {str(metric): 2}}),
            (DAY + timedelta(1), {"metrics": {str(metric): 9}}),
        ):
            assert create(conn, day, id=str(client_id), **payload) == entry
        archive(conn, metric, True)
        assert create(conn, id=str(client_id), metrics={str(metric): 3}) == entry

        assert get(conn, client_id) == [entry]
        assert [row["id"] for row in listed(conn)] == [client_id]
        assert tags(conn) == ["first"]


@pytest.mark.parametrize("value", UNUSABLE_IN_SQL)
def test_unusable_client_id_is_refused(tenants: Tenants, value: str) -> None:
    with tenants.as_user(tenants.a) as conn:
        with raises_code("JL422", "invalid_id"), conn.transaction():
            create(conn, id=value)
        assert listed(conn) == []


# --- Tags ---


def test_tags_are_trimmed_lowercased_and_distinct(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn, tags=[" Work ", "work", "\tDeep  Work\n", "", "  ", None, "ÉTUDE"])

        assert entry["tags"] == ["deep  work", "étude", "work"]
        assert sorted(tags(conn)) == sorted(entry["tags"])


@pytest.mark.parametrize("name", ["", " ", " a", "a ", "a\n", "A"])
def test_table_rejects_other_tags(
    transaction: psycopg.Connection, tenants: Tenants, name: str
) -> None:
    set_user(transaction, tenants.a.id)

    with pytest.raises(CheckViolation):
        transaction.execute("INSERT INTO app.tags (name) VALUES (%s)", (name,))


def test_tags_list_has_used_tags_by_name(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        assert tags(conn) == []
        entry = create(conn, tags=["b", "c"])
        create(conn, DAY + timedelta(1), tags=["a", "b"])
        assert tags(conn) == ["a", "b", "c"]

        replace(conn, entry["id"])
        assert tags(conn) == ["a", "b"]

        # A tag that was left unused comes back
        replace(conn, entry["id"], tags=["c"])
        assert tags(conn) == ["a", "b", "c"]


# --- Values ---


@pytest.mark.parametrize(
    ("kind", "low", "high", "accepted", "rejected"),
    [
        ("number", 0, 14, [0, 7.25, 14], [-0.01, 14.01]),
        ("number", None, None, [-1e9, 0, 0.1, 1e9], []),
        ("number", 1, None, [1, 1e9], [0.99]),
        ("number", None, 1, [-1e9, 1], [1.01]),
        ("integer", -2, 2, [-2, 0, 2, 2.0], [-3, 3, 0.5]),
        ("integer", None, None, [-100, 100], [0.5, -0.5]),
        ("scale", 1, 5, [1, 3, 5], [0, 6, 2.5]),
        ("scale", None, None, [-1, 9], [2.5]),
        ("boolean", 0, 1, [0, 1], [-1, 2, 0.5]),
        ("boolean", None, None, [0, 1], [-1, 2, 0.5]),
        ("duration", None, None, [0, 90], [-1, 1.5]),
        ("duration", 10, 20, [10, 20], [9, 21, 10.5]),
        ("duration", -5, None, [0], [-1]),
    ],
)
def test_kinds_and_ranges(
    tenants: Tenants,
    kind: str,
    low: int | None,
    high: int | None,
    accepted: list[float],
    rejected: list[object],
) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn)["id"]
        metric = new_metric(conn, kind, min=low, max=high)
        for value in accepted:
            set_values(conn, entry, {metric: value})
            assert values(conn, entry) == {metric: value}

        # Of any kind, what is not a number
        never: list[object] = ["NaN", "Infinity", "-Infinity", "1", "", True, False, [1], {}]
        for value in [*rejected, *never]:
            with raises_code("JL422", "invalid_value"), conn.transaction():
                set_values(conn, entry, {metric: value})
            with raises_code("JL422", "invalid_value"), conn.transaction():
                log(conn, {metric: value}, DAY + timedelta(1))

        assert values(conn, entry) == {metric: accepted[-1]}
        # A failed log leaves no entry
        assert len(listed(conn)) == 1


@pytest.mark.parametrize("kind", ["number", "integer", "scale", "duration", "boolean"])
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_table_rejects_nan_and_infinity(
    transaction: psycopg.Connection, tenants: Tenants, kind: str, value: str
) -> None:
    set_user(transaction, tenants.a.id)
    metric = new_metric(transaction, kind)
    entry = create(transaction)["id"]

    with pytest.raises(psycopg.DatabaseError) as error:
        transaction.execute(
            "INSERT INTO app.entry_metrics (entry_id, metric_id, value) VALUES (%s, %s, %s)",
            (entry, metric, Decimal(value)),
        )
    assert error.value.sqlstate in ("23514", "JL422")
    if kind == "number":
        assert isinstance(error.value, CheckViolation)


def test_trigger_checks_a_direct_update(transaction: psycopg.Connection, tenants: Tenants) -> None:
    set_user(transaction, tenants.a.id)
    metric = new_metric(transaction, "scale", min=1, max=5)
    set_values(transaction, create(transaction)["id"], {metric: 3})

    with raises_code("JL422", "invalid_value"):
        transaction.execute("UPDATE app.entry_metrics SET value = 6")


def test_set_changes_only_what_it_is_given(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        one, two, three = (new_metric(conn) for _ in range(3))
        entry = create(conn, title="Day", body="Text", tags=["work"])
        set_values(conn, entry["id"], {one: 1, two: 2})
        other = log(conn, {two: 2}, DAY + timedelta(1))["id"]

        (after,) = set_values(conn, entry["id"], {two: None, three: 3, one: 1.5})

        assert after == {
            **entry,
            "metrics": {str(one): 1.5, str(three): 3},
            "updated_at": after["updated_at"],
        }
        assert set_values(conn, entry["id"], {}) == [after]
        # Removing what is not there
        assert set_values(conn, entry["id"], {two: None}) == [after]
        assert values(conn, other) == {two: 2}


def test_one_wrong_value_saves_none(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        good, bad = new_metric(conn), new_metric(conn, "boolean")
        entry = create(conn)["id"]
        for payload in ({good: 1, bad: 2}, {bad: 2, good: 1}):
            with raises_code("JL422", "invalid_value"), conn.transaction():
                set_values(conn, entry, payload)

        assert values(conn, entry) == {}


def test_archived_metric_keeps_stored_values(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn, "integer", min=0, max=5)
        entry = log(conn, {metric: 1})["id"]
        archive(conn, metric, True)

        with raises_code("JL422", "metric_archived"), conn.transaction():
            create(conn, DAY + timedelta(1), metrics={str(metric): 1})
        with raises_code("JL422", "metric_archived"), conn.transaction():
            log(conn, {metric: 1}, DAY + timedelta(2))

        set_values(conn, entry, {metric: 2})
        assert values(conn, entry) == {metric: 2}
        log(conn, {metric: 3})
        assert values(conn, entry) == {metric: 3}
        with raises_code("JL422", "invalid_value"), conn.transaction():
            set_values(conn, entry, {metric: 6})

        set_values(conn, entry, {metric: None})
        assert values(conn, entry) == {}
        with raises_code("JL422", "metric_archived"), conn.transaction():
            set_values(conn, entry, {metric: 2})

        archive(conn, metric, False)
        set_values(conn, entry, {metric: 2})
        assert values(conn, entry) == {metric: 2}


# --- Quick log ---


def test_log_creates_the_entry(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        entry = log(conn, {metric: 2})

        assert (entry["entry_date"], entry["title"], entry["body"]) == (DAY, "", "")
        assert (entry["tags"], entry["metrics"]) == ([], {str(metric): 2})
        assert get(conn, entry["id"]) == [entry]


def test_log_twice_keeps_text_tags_and_other_values(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        one, two, three = (new_metric(conn) for _ in range(3))
        first = log(conn, {one: 1, two: 2, three: 3})
        replace(conn, first["id"], title="Day", body="Text", tags=["work"])

        second = log(conn, {one: 10, three: None})

        assert second == {
            **first,
            "title": "Day",
            "body": "Text",
            "tags": ["work"],
            "metrics": {str(one): 10, str(two): 2},
            "updated_at": second["updated_at"],
        }
        assert len(listed(conn)) == 1


def test_log_leaves_entries_written_by_hand(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        written = create(conn, title="By hand", metrics={str(metric): 1})
        assert day_log(conn) == []

        logged = log(conn, {metric: 2})
        later = create(conn, title="Later")

        assert day_log(conn) == [logged]
        assert log(conn, {metric: 3})["id"] == logged["id"]
        assert values(conn, logged["id"]) == {metric: 3}
        assert get(conn, written["id"]) == [written]
        assert get(conn, later["id"]) == [later]
        assert len(listed(conn)) == 3


def test_log_after_its_entry_is_deleted_makes_another(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        written = create(conn)
        first = log(conn, {})
        delete(conn, first["id"])
        assert day_log(conn) == []

        assert log(conn, {})["id"] not in (first["id"], written["id"])


# --- History (spec 13) ---


def test_history_has_each_changed_field(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        kept, changed, removed, added = (str(new_metric(conn)) for _ in range(4))
        entry = create(
            conn,
            entry_time="21:40",
            title="Old",
            body="Old\ntext",
            tags=["old", "kept"],
            metrics={kept: 1, changed: 2, removed: 0},
        )["id"]
        assert revisions(conn, entry) == []

        texts = {"title": "New", "body": "New\ntext", "tags": ["new", "kept"]}
        values_ = {kept: 1, changed: 2.5, removed: None, added: 0}
        replace(conn, entry, DAY, entry_time="08:05", **texts, metrics=values_)

        # One save, one row
        assert revisions(conn, entry) == [
            {
                "entry_time": {"from": "21:40:00", "to": "08:05:00"},
                "title": {"from": "Old", "to": "New"},
                "body": {"from": "Old\ntext", "to": "New\ntext"},
                "tags": {"from": ["kept", "old"], "to": ["kept", "new"]},
                "metrics": {
                    changed: {"from": 2, "to": 2.5},
                    removed: {"from": 0, "to": None},
                    added: {"from": None, "to": 0},
                },
            }
        ]

        # Only what differs, newest first
        replace(conn, entry, DAY, entry_time=None, **{**texts, "title": ""})
        assert len(revisions(conn, entry)) == 2
        assert revisions(conn, entry)[0] == {
            "entry_time": {"from": "08:05:00", "to": None},
            "title": {"from": "New", "to": ""},
        }


def test_save_without_a_change_leaves_no_trace(tenants: Tenants) -> None:
    texts = {"title": "Day", "body": "Text", "tags": ["a", "b"]}
    with tenants.as_user(tenants.a) as conn:
        metric = str(new_metric(conn))
        entry = create(conn, DAY, entry_time="21:40", **texts, metrics={metric: 2})
        logged = log(conn, {UUID(metric): 1})
    with tenants.as_user(tenants.a) as conn:
        # Other spellings of the same
        same = {**texts, "tags": [" B", "a", "A"], "metrics": {metric: 2.0}}
        assert replace(conn, entry["id"], DAY, entry_time="21:40", **same) == [entry]
        assert replace(conn, entry["id"], DAY, **texts) == [entry]
        for values_ in ({UUID(metric): 1}, {}):
            assert log(conn, values_) == logged

        assert revisions(conn, entry["id"]) == revisions(conn, logged["id"]) == []


def test_refused_save_leaves_no_history(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn, "scale", min=1, max=5)
        entry = create(conn, title="Old")["id"]
        past = create(conn, DAY - timedelta(1), title="Old")["id"]
        with raises_code("JL422", "invalid_value"), conn.transaction():
            replace(conn, entry, title="New", metrics={str(metric): 6})
        with raises_code("JL409", "entry_locked"), conn.transaction():
            replace(conn, past, DAY - timedelta(1), title="New")

        assert revisions(conn, entry) == revisions(conn, past) == []


def test_log_writes_history_of_a_stored_entry(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        one, two = new_metric(conn), new_metric(conn)
        entry = log(conn, {one: 1})
        assert revisions(conn, entry["id"]) == []
    with tenants.as_user(tenants.a) as conn:
        after = log(conn, {one: 1, two: 2})

        assert after["updated_at"] > entry["updated_at"]
        assert revisions(conn, entry["id"]) == [{"metrics": {str(two): {"from": None, "to": 2}}}]


def test_history_goes_with_its_entry(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        gone, kept = create(conn)["id"], create(conn)["id"]
        for entry in (gone, kept):
            replace(conn, entry, title="New")
        assert delete(conn, gone) is True

    rows = query(
        superuser,
        b"SELECT entry_id FROM app.entry_revisions WHERE user_id = %s",
        tenants.a.id,
    )
    assert [row["entry_id"] for row in rows] == [kept]


def test_api_cannot_write_history(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn)["id"]
        with pytest.raises(InsufficientPrivilege):
            query(conn, b"SELECT app.entry_revision_add(%s, '{}')", entry)


def test_saves_at_once_are_each_in_the_history(
    tenants: Tenants, superuser: psycopg.Connection
) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn, title="Old")["id"]

    race(
        superuser,
        tenants,
        lambda conn: replace(conn, entry, title="First"),
        lambda conn: replace(conn, entry, title="Second"),
    ).result()

    with tenants.as_user(tenants.a) as conn:
        assert revisions(conn, entry) == [
            {"title": {"from": "First", "to": "Second"}},
            {"title": {"from": "Old", "to": "First"}},
        ]


# --- Ranges and stored values ---


def test_range_that_excludes_a_stored_value_is_refused(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn, min=0, max=10)
        for day, value in enumerate([2, 5, 8]):
            log(conn, {metric: value}, DAY + timedelta(day))
        before = query(conn, b"SELECT * FROM app.metrics_list(true)")

        for changes in ({"min": 3}, {"max": 7}, {"min": 2.01}, {"max": 7.99, "name": "X"}):
            with raises_code("JL409", "values_out_of_range"), conn.transaction():
                update(conn, metric, **changes)
        assert query(conn, b"SELECT * FROM app.metrics_list(true)") == before

        (row,) = update(conn, metric, min=2, max=8)
        assert (row["min"], row["max"]) == (2, 8)
        (row,) = update(conn, metric, min=None, max=None)
        assert (row["min"], row["max"]) == (None, None)


def test_range_ignores_removed_and_other_values(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric, other = new_metric(conn), new_metric(conn)
        entry = log(conn, {metric: 100, other: 100})["id"]
        set_values(conn, entry, {metric: None})

        assert len(update(conn, metric, max=1)) == 1


@pytest.fixture
def database_at_0004(migrated_db: TestDatabase) -> Iterator[TestDatabase]:
    """Rebuilt from zero up to 0004. The other tests get a complete database back."""
    rebuild_database(migrated_db.superuser_url)
    upgrade(migrated_db.owner_url, "0004")
    yield migrated_db
    rebuild_database(migrated_db.superuser_url)
    upgrade_to_head(migrated_db.owner_url)


def test_migration_replaces_metric_update(database_at_0004: TestDatabase) -> None:
    db = database_at_0004
    with psycopg.connect(db.owner_url, autocommit=True) as owner:
        tenant = create_user(owner, "a@example.com")
        # What a database that has had 0004 for a while holds: no check of stored values
        owner.execute(
            """
            DROP FUNCTION app.metric_update(uuid, jsonb);
            CREATE FUNCTION app.metric_update(p_id uuid, p_payload jsonb)
            RETURNS TABLE (
              id uuid, key text, name text, unit text, kind text,
              min numeric, max numeric, default_agg text, archived boolean
            )
            LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
            AS $$
              UPDATE app.metric_definitions m SET max = (p_payload->>'max')::numeric
              WHERE m.id = p_id
              RETURNING m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg,
                m.archived
            $$
            """
        )

    upgrade_to_head(db.owner_url)

    with Tenants(tenant, tenant, db.api_url).as_user(tenant) as conn:
        metric = new_metric(conn)
        log(conn, {metric: 5})
        with raises_code("JL409", "values_out_of_range"):
            update(conn, metric, max=4)


# --- At the same time ---


def test_range_waits_for_a_value(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric, entry = new_metric(conn), create(conn)["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: set_values(conn, entry, {metric: 5}),
        lambda conn: update(conn, metric, max=4),
    )

    with raises_code("JL409", "values_out_of_range"):
        result.result()


def test_value_waits_for_a_range(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric, entry = new_metric(conn), create(conn)["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: update(conn, metric, max=4),
        lambda conn: set_values(conn, entry, {metric: 5}),
    )

    with raises_code("JL422", "invalid_value"):
        result.result()


def test_value_waits_for_archiving(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric, entry = new_metric(conn), create(conn)["id"]

    result = race(
        superuser,
        tenants,
        lambda conn: archive(conn, metric, True),
        lambda conn: set_values(conn, entry, {metric: 5}),
    )

    with raises_code("JL422", "metric_archived"):
        result.result()


def test_change_waits_for_removal(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        metric, entry = new_metric(conn), create(conn)["id"]
        set_values(conn, entry, {metric: 5})
        archive(conn, metric, True)

    result = race(
        superuser,
        tenants,
        lambda conn: set_values(conn, entry, {metric: None}),
        lambda conn: set_values(conn, entry, {metric: 6}),
    )

    with raises_code("JL422", "metric_archived"):
        result.result()


def test_log_waits_for_the_entry(tenants: Tenants, superuser: psycopg.Connection) -> None:
    with tenants.as_user(tenants.a) as conn:
        one, two = new_metric(conn), new_metric(conn)

    race(
        superuser,
        tenants,
        lambda conn: log(conn, {one: 1}),
        lambda conn: log(conn, {two: 2}),
    ).result()

    with tenants.as_user(tenants.a) as conn:
        (entry,) = listed(conn)
        assert values(conn, entry["id"]) == {one: 1, two: 2}


def check(passed: bool) -> None:
    assert passed


def test_replay_waits_for_the_first_attempt(
    tenants: Tenants, superuser: psycopg.Connection
) -> None:
    client_id = str(uuid4())

    race(
        superuser,
        tenants,
        lambda conn: create(conn, id=client_id, title="First"),
        # The answer is the stored entry
        lambda conn: check(create(conn, id=client_id, title="Second")["title"] == "First"),
    ).result()

    with tenants.as_user(tenants.a) as conn:
        assert [row["title"] for row in listed(conn)] == ["First"]


def test_new_tag_is_shared(tenants: Tenants, superuser: psycopg.Connection) -> None:
    race(
        superuser,
        tenants,
        lambda conn: create(conn, tags=["work"]),
        lambda conn: create(conn, DAY + timedelta(1), tags=["work"]),
    ).result()

    with tenants.as_user(tenants.a) as conn:
        assert [row["tags"] for row in listed(conn)] == [["work"], ["work"]]


# --- Listing ---


def test_list_has_tags_but_no_body_or_values(tenants: Tenants) -> None:
    with tenants.as_user(tenants.a) as conn:
        entry = create(conn, title="Day", body="Text", tags=["b", "a"])
        bare = create(conn, DAY - timedelta(1))
        columns = ("id", "entry_date", "entry_time", "title", "tags", "created_at", "updated_at")

        assert listed(conn) == [
            {column: row[column] for column in columns} for row in (entry, bare)
        ]


@pytest.fixture
def ten_days(tenants: Tenants) -> Tenants:
    """Ten entries, with gaps; every other one tagged, also with another tag."""
    for tenant in (tenants.a, tenants.b):
        with tenants.as_user(tenant) as conn:
            for number in (3, 1, 4, 0, 5, 9, 2, 6, 8, 7):
                create(
                    conn,
                    DAY + timedelta(number * 3),
                    title=str(number),
                    tags=["even", "also"] if number % 2 == 0 else ["odd"],
                )
    return tenants


@pytest.mark.parametrize(
    ("start", "end", "tag", "expected"),
    [
        (None, None, None, "9876543210"),
        (None, None, "even", "86420"),
        (None, None, " Even ", "86420"),
        (None, None, "none", ""),
        (None, None, "", ""),
        (3, 6, None, "6543"),
        (3, None, None, "9876543"),
        (None, 6, None, "6543210"),
        (3, 6, "even", "64"),
        (3, 3, None, "3"),
        (6, 3, None, ""),
    ],
)
@pytest.mark.parametrize("limit", [1, 2, 5, 10, 100])
def test_paging_returns_each_once(
    ten_days: Tenants,
    start: int | None,
    end: int | None,
    tag: str | None,
    expected: str,
    limit: int,
) -> None:
    first = None if start is None else DAY + timedelta(start * 3)
    last = None if end is None else DAY + timedelta(end * 3)
    found: list[str] = []
    cursor: DictRow | None = None
    with ten_days.as_user(ten_days.a) as conn:
        while page := listed(conn, first, last, tag, cursor, limit):
            assert len(page) <= limit
            assert len(found) < 10, "a page repeats"
            found += [row["title"] for row in page]
            cursor = page[-1]

    assert found == list(expected)


@pytest.mark.parametrize("limit", [1, 2, 3, 100])
@pytest.mark.parametrize("tag", [None, "kept"])
def test_paging_inside_a_date(tenants: Tenants, limit: int, tag: str | None) -> None:
    """Newest first by time; equal times by id; without a time, last, as 00:00."""
    times = ["08:05", None, "21:40", "08:05", "00:00", None, "00:01"]
    with tenants.as_user(tenants.a) as conn:
        rows: list[DictRow] = []
        for day in (DAY - timedelta(1), DAY, DAY + timedelta(1), DAY + timedelta(2)):
            for moment in times:
                rows.append(create(conn, day, entry_time=moment, tags=["kept"]))
                create(conn, day, entry_time=moment, tags=["other"])
        if tag is None:
            rows = listed(conn)
            assert len(rows) == 8 * len(times)
        expected = sorted(
            (row for row in rows if DAY <= row["entry_date"] <= DAY + timedelta(1)),
            key=lambda row: (row["entry_date"], row["entry_time"] or time(0), row["id"]),
            reverse=True,
        )

        found: list[UUID] = []
        cursor: DictRow | None = None
        while page := listed(conn, DAY, DAY + timedelta(1), tag, cursor, limit):
            assert len(found) < len(expected), "a page repeats"
            found += [row["id"] for row in page]
            cursor = page[-1]

    assert found == [row["id"] for row in expected]


# --- Isolation ---


@pytest.fixture
def day_of_a(tenants: Tenants) -> DictRow:
    """An entry of A with a tag and a value, with the metric's id."""
    with tenants.as_user(tenants.a) as conn:
        metric = new_metric(conn)
        # The quick log's entry, so that every function can find it
        entry = log(conn, {metric: 5})["id"]
        replace(conn, entry, title="Private", tags=["private"])
        return {**get(conn, entry)[0], "metric": metric}


def test_entry_of_another_user_is_out_of_reach(tenants: Tenants, day_of_a: DictRow) -> None:
    entry = day_of_a["id"]
    with tenants.as_user(tenants.b) as conn:
        assert get(conn, entry) == []
        assert revisions(conn, entry) == []
        assert listed(conn) == []
        assert listed(conn, tag="private") == []
        assert day_log(conn) == []
        assert tags(conn) == []
        assert replace(conn, entry, title="Stolen") == []
        assert set_values(conn, entry, {new_metric(conn): 1}) == []
        assert set_values(conn, entry, {day_of_a["metric"]: 1}) == []
        assert delete(conn, entry) is False
        # The same date and tag make B's own
        own = log(conn, {})
        assert own["id"] != entry
        replace(conn, own["id"], tags=["private"])
        assert delete(conn, own["id"]) is True

    with tenants.as_user(tenants.a) as conn:
        assert get(conn, entry) == [{k: v for k, v in day_of_a.items() if k != "metric"}]


def test_metric_of_another_user_is_unknown(tenants: Tenants, day_of_a: DictRow) -> None:
    with tenants.as_user(tenants.b) as conn:
        entry = create(conn)["id"]
        for metric in (day_of_a["metric"], uuid4()):
            for value in (1, None, "x"):
                with raises_code("JL422", "unknown_metric"), conn.transaction():
                    set_values(conn, entry, {metric: value})
                with raises_code("JL422", "unknown_metric"), conn.transaction():
                    log(conn, {metric: value})
                with raises_code("JL422", "unknown_metric"), conn.transaction():
                    log(conn, {metric: value}, DAY + timedelta(1))
        with raises_code("JL422", "unknown_metric"), conn.transaction():
            replace(conn, entry, metrics={"mood": 1})

        assert values(conn, entry) == {}
        assert len(listed(conn)) == 1


def test_range_ignores_values_of_another_user(tenants: Tenants, day_of_a: DictRow) -> None:
    with tenants.as_user(tenants.b) as conn:
        assert update(conn, day_of_a["metric"], max=1) == []
        assert len(update(conn, new_metric(conn), max=1)) == 1


@pytest.mark.parametrize("table", TABLES)
def test_rows_of_another_user_are_hidden_from_the_owner(
    transaction: psycopg.Connection,
    superuser: psycopg.Connection,
    tenants: Tenants,
    day_of_a: DictRow,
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
    "entries": "INSERT INTO app.entries (user_id, entry_date) VALUES (%(a)s, '2026-03-09')",
    "entry_revisions": (
        "INSERT INTO app.entry_revisions (user_id, entry_id, changes)"
        """ VALUES (%(a)s, %(entry_a)s, '{"title": {}}')"""
    ),
    "tags": "INSERT INTO app.tags (user_id, name) VALUES (%(a)s, 'stolen')",
    "entry_tags": (
        "INSERT INTO app.entry_tags (user_id, entry_id, tag_id)"
        " VALUES (%(a)s, %(entry_a)s, %(tag_a)s)"
    ),
    "entry_metrics": (
        "INSERT INTO app.entry_metrics (user_id, entry_id, metric_id, value)"
        " VALUES (%(a)s, %(entry_a)s, %(metric_a)s, 1)"
    ),
}

REFERENCES = [
    """INSERT INTO app.entry_revisions (entry_id, changes) VALUES (%(entry_a)s, '{"title": {}}')""",
    "INSERT INTO app.entry_tags (entry_id, tag_id) VALUES (%(entry_a)s, %(tag_b)s)",
    "INSERT INTO app.entry_tags (entry_id, tag_id) VALUES (%(entry_b)s, %(tag_a)s)",
    "INSERT INTO app.entry_metrics (entry_id, metric_id, value)"
    " VALUES (%(entry_a)s, %(metric_b)s, 1)",
    "INSERT INTO app.entry_metrics (entry_id, metric_id, value)"
    " VALUES (%(entry_b)s, %(metric_a)s, 1)",
]


@pytest.fixture
def ids(tenants: Tenants, superuser: psycopg.Connection, day_of_a: DictRow) -> dict[str, UUID]:
    with tenants.as_user(tenants.b) as conn:
        metric = new_metric(conn)
        entry = create(conn, tags=["own"])["id"]

    def tag(tenant: Tenant) -> UUID:
        (row,) = query(superuser, b"SELECT id FROM app.tags WHERE user_id = %s", tenant.id)
        return row["id"]

    return {
        "a": tenants.a.id,
        "entry_a": day_of_a["id"],
        "metric_a": day_of_a["metric"],
        "tag_a": tag(tenants.a),
        "entry_b": entry,
        "metric_b": metric,
        "tag_b": tag(tenants.b),
    }


@pytest.mark.parametrize("table", TABLES)
def test_rows_cannot_be_inserted_for_another_user(
    transaction: psycopg.Connection, tenants: Tenants, ids: dict[str, UUID], table: str
) -> None:
    # The trigger would not find the metric
    transaction.execute("ALTER TABLE app.entry_metrics DISABLE TRIGGER entry_metrics_check")
    set_user(transaction, tenants.b.id)

    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        transaction.execute(INSERTS[table].encode(), ids)


@pytest.mark.parametrize("statement", REFERENCES)
def test_rows_of_another_user_cannot_be_referenced(
    transaction: psycopg.Connection, tenants: Tenants, ids: dict[str, UUID], statement: str
) -> None:
    # The trigger would not find the metric
    transaction.execute("ALTER TABLE app.entry_metrics DISABLE TRIGGER entry_metrics_check")
    set_user(transaction, tenants.b.id)

    with pytest.raises(ForeignKeyViolation):
        transaction.execute(statement.encode(), ids)


def test_entry_metrics_check_sees_every_write(
    transaction: psycopg.Connection, tenants: Tenants, ids: dict[str, UUID]
) -> None:
    """Also one that goes around app.entry_metrics_set."""
    set_user(transaction, tenants.b.id)
    row = {**ids, "metric_b": new_metric(transaction, "integer", min=0, max=20)}
    insert = (
        b"INSERT INTO app.entry_metrics (entry_id, metric_id, value)"
        b" VALUES (%(entry_b)s, %(metric_b)s, %(value)s)"
    )
    for value in (-1, 21, 1.5):
        with raises_code("JL422", "invalid_value"), transaction.transaction():
            transaction.execute(insert, {**row, "value": value})

    transaction.execute(insert, {**row, "value": 20})
    with raises_code("JL422", "invalid_value"):
        transaction.execute("UPDATE app.entry_metrics SET value = 21")


def test_trigger_does_not_find_a_metric_of_another_user(
    transaction: psycopg.Connection, tenants: Tenants, ids: dict[str, UUID]
) -> None:
    set_user(transaction, tenants.b.id)

    with raises_code("JL422", "unknown_metric"):
        transaction.execute(REFERENCES[-1].encode(), ids)


def test_helper_cannot_link_to_an_entry_of_another_user(
    transaction: psycopg.Connection, tenants: Tenants, ids: dict[str, UUID]
) -> None:
    set_user(transaction, tenants.b.id)

    with pytest.raises(ForeignKeyViolation):
        transaction.execute("SELECT app.entry_tags_set(%s, %s)", (ids["entry_a"], Jsonb(["own"])))


def test_without_a_user_there_are_no_entries(api: psycopg.Connection, day_of_a: DictRow) -> None:
    assert get(api, day_of_a["id"]) == []
    assert listed(api) == []
    assert tags(api) == []
    assert replace(api, day_of_a["id"]) == []
    assert set_values(api, day_of_a["id"], {day_of_a["metric"]: 1}) == []
    assert delete(api, day_of_a["id"]) is False
    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        create(api)
    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        log(api, {})
