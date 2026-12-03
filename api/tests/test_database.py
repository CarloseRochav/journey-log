from collections.abc import Iterator

import psycopg
import pytest
from psycopg.errors import InsufficientPrivilege

from conftest import TestDatabase
from database import require_test_database, run_bootstrap, upgrade_to_head

ROLES = ["journey_owner", "journey_api"]
DATABASES = ["journey", "journey_test"]


@pytest.fixture
def owner_table(owner: psycopg.Connection) -> Iterator[None]:
    owner.execute("CREATE TABLE app.probe (id int)")
    yield
    owner.execute("DROP TABLE app.probe")


@pytest.fixture
def owner_function(owner: psycopg.Connection) -> Iterator[None]:
    owner.execute("CREATE FUNCTION app.probe() RETURNS int LANGUAGE sql AS 'SELECT 1'")
    yield
    owner.execute("DROP FUNCTION app.probe()")


def role_attributes(conn: psycopg.Connection, role: str) -> tuple[bool, ...] | None:
    return conn.execute(
        "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb"
        " FROM pg_roles WHERE rolname = %s",
        (role,),
    ).fetchone()


def version_and_schema(conn: psycopg.Connection) -> list[tuple[str, ...]]:
    # xmin changes when a row is rewritten, so equal values mean nothing was touched
    return conn.execute(
        "SELECT version_num, xmin::text FROM public.alembic_version"
        " UNION ALL SELECT nspname, xmin::text FROM pg_namespace WHERE nspname = 'app'"
    ).fetchall()


@pytest.mark.parametrize("role", ROLES)
def test_role_has_no_powerful_attributes(owner: psycopg.Connection, role: str) -> None:
    assert role_attributes(owner, role) == (False, False, False, False)


@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize(
    ("privilege", "expected"), [("CONNECT", True), ("CREATE", False), ("TEMP", False)]
)
def test_api_can_only_connect_to_database(
    api: psycopg.Connection, database: str, privilege: str, expected: bool
) -> None:
    row = api.execute("SELECT has_database_privilege(%s, %s)", (database, privilege)).fetchone()

    assert row == (expected,)


def test_api_can_use_schema_app(api: psycopg.Connection) -> None:
    row = api.execute("SELECT has_schema_privilege('app', 'USAGE')").fetchone()

    assert row == (True,)


def test_api_cannot_create_in_schema_app(api: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege):
        api.execute("CREATE TABLE app.intruder (id int)")


@pytest.mark.usefixtures("owner_table")
def test_api_cannot_read_owner_table(api: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege, match="permission denied for table probe"):
        api.execute("SELECT * FROM app.probe")


@pytest.mark.usefixtures("owner_function")
def test_api_needs_grant_to_execute_function(
    owner: psycopg.Connection, api: psycopg.Connection
) -> None:
    with pytest.raises(InsufficientPrivilege, match="permission denied for function probe"):
        api.execute("SELECT app.probe()")

    owner.execute("GRANT EXECUTE ON FUNCTION app.probe() TO journey_api")

    assert api.execute("SELECT app.probe()").fetchone() == (1,)


def test_upgrade_twice_is_a_no_op(migrated_db: TestDatabase, owner: psycopg.Connection) -> None:
    before = version_and_schema(owner)
    assert len(before) == 2

    upgrade_to_head(migrated_db.owner_url)

    assert version_and_schema(owner) == before


def test_bootstrap_can_run_twice(migrated_db: TestDatabase) -> None:
    run_bootstrap(migrated_db.superuser_url)
    run_bootstrap(migrated_db.superuser_url)

    for url in (migrated_db.owner_url, migrated_db.api_url):
        with psycopg.connect(url) as conn:
            for role in ROLES:
                assert role_attributes(conn, role) == (False, False, False, False)
            # LOGIN and BYPASSRLS only; journey_restore exists only during a restore
            assert role_attributes(conn, "journey_backup") == (False, True, False, False)
            login = conn.execute(
                "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'journey_backup'"
            ).fetchone()
            assert login == (True,)
            restore = conn.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = 'journey_restore'"
            ).fetchone()
            assert restore is None


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://journey_owner@db/journey",
        "postgresql://journey_owner@db/journey_test2",
        "postgresql://journey_owner@db",
    ],
)
def test_only_the_test_database_is_accepted(url: str) -> None:
    with pytest.raises(RuntimeError, match="only run against journey_test"):
        require_test_database(url)
