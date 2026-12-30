"""journey_backup reads every row and can change nothing. See docs/specs/06-production.md."""

import json
import os
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast
from uuid import UUID

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.errors import InsufficientPrivilege

import catalog
from conftest import Tenants, TestDatabase, new_session
from database import TEST_DATABASE, require_test_database
from exports import Data, fill, revise

BACKUP = "journey_backup"
MANIFEST = Path(__file__).resolve().parents[1] / "backup" / "manifest.sql"
STUDY_TABLES = ("study_topics", "study_notes")


@pytest.fixture
def backup(migrated_db: TestDatabase) -> Iterator[psycopg.Connection]:
    """journey_backup on journey_test; it needs no app.user_id, because of BYPASSRLS."""
    url = require_test_database(os.environ["JOURNEY_TEST_BACKUP_URL"])
    with psycopg.connect(url, autocommit=True) as conn:
        yield conn


@dataclass(frozen=True)
class Filled:
    tenants: Tenants
    a: Data
    b: Data


@pytest.fixture
def filled_data(tenants: Tenants, superuser: psycopg.Connection) -> Filled:
    """Both users with something in every table with a user, and the ids fill made."""
    made: list[Data] = []
    for tenant, name, day in (
        (tenants.a, "of_a", date(2026, 3, 1)),
        (tenants.b, "of_b", date(2026, 5, 1)),
    ):
        made.append(fill(tenants, tenant, name, day))
        revise(superuser, tenant, made[-1].full, name)
        new_session(tenants, tenant)  # fill leaves sessions empty
    return Filled(tenants, made[0], made[1])


@pytest.fixture
def filled(filled_data: Filled) -> Tenants:
    """Both users with something in every table with a user."""
    return filled_data.tenants


@pytest.fixture
def rolled_back(migrated_db: TestDatabase) -> Iterator[psycopg.Connection]:
    """The superuser in a transaction that is rolled back; role DDL is transactional."""
    with psycopg.connect(migrated_db.superuser_url, dbname=TEST_DATABASE) as conn:
        yield conn
        conn.rollback()


def app_tables(conn: psycopg.Connection) -> set[str]:
    return catalog.names(
        conn,
        b"""
        SELECT c.relname FROM pg_class c
        WHERE c.relnamespace = 'app'::regnamespace AND c.relkind IN ('r', 'p')
        """,
    )


def first_column(conn: psycopg.Connection, table: str) -> str:
    row = conn.execute(
        """
        SELECT a.attname FROM pg_attribute a
        WHERE a.attrelid = ('app.' || quote_ident(%s))::regclass
          AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY a.attnum LIMIT 1
        """,
        (table,),
    ).fetchone()
    assert row is not None
    return str(row[0])


def rows_per_user(conn: psycopg.Connection, table: str, users: list[UUID]) -> dict[UUID, int]:
    statement = sql.SQL(
        "SELECT user_id, count(*) FROM app.{} WHERE user_id = ANY(%s) GROUP BY user_id"
    ).format(sql.Identifier(table))
    return {row[0]: row[1] for row in conn.execute(statement, (users,))}


def test_backup_has_bypassrls_and_no_other_powerful_attribute(
    superuser: psycopg.Connection,
) -> None:
    row = superuser.execute(
        "SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb"
        " FROM pg_roles WHERE rolname = %s",
        (BACKUP,),
    ).fetchone()

    assert row == (True, False, True, False, False)


def test_backup_is_only_a_member_of_pg_read_all_data(superuser: psycopg.Connection) -> None:
    memberships = catalog.names(
        superuser,
        b"""
        SELECT m.roleid::regrole::text FROM pg_auth_members m
        WHERE m.member = 'journey_backup'::regrole
        """,
    )

    assert memberships == {"pg_read_all_data"}


def test_backup_reads_every_row_of_every_tenant_table_for_two_users(
    filled: Tenants, superuser: psycopg.Connection, backup: psycopg.Connection
) -> None:
    users = [filled.a.id, filled.b.id]
    tables = catalog.tables_with_a_user(superuser)
    assert tables, "no tenant tables found"

    for table in tables:
        expected = rows_per_user(superuser, table, users)
        assert set(expected) == set(users), f"no rows of both users in {table}"
        assert rows_per_user(backup, table, users) == expected, table


def test_backup_reads_both_users(
    filled: Tenants, superuser: psycopg.Connection, backup: psycopg.Connection
) -> None:
    users = [filled.a.id, filled.b.id]
    statement = b"SELECT id FROM app.users WHERE id = ANY(%s) ORDER BY id"

    assert (
        backup.execute(statement, (users,)).fetchall()
        == superuser.execute(statement, (users,)).fetchall()
    )
    assert len(backup.execute(statement, (users,)).fetchall()) == 2


def test_backup_can_select_every_app_table(superuser: psycopg.Connection) -> None:
    unreadable = catalog.names(
        superuser,
        b"""
        SELECT c.relname FROM pg_class c
        WHERE c.relnamespace = 'app'::regnamespace AND c.relkind IN ('r', 'p')
          AND NOT has_table_privilege('journey_backup', c.oid, 'SELECT')
        """,
    )

    assert unreadable == set()


@pytest.mark.parametrize("action", ["INSERT", "UPDATE", "DELETE", "TRUNCATE"])
def test_backup_cannot_write_any_app_table(
    superuser: psycopg.Connection, backup: psycopg.Connection, action: str
) -> None:
    tables = app_tables(superuser)
    assert tables, "no app tables found"

    for table in sorted(tables):
        name = sql.Identifier("app", table)
        statement: sql.Composed
        if action == "INSERT":
            statement = sql.SQL("INSERT INTO {} DEFAULT VALUES").format(name)
        elif action == "UPDATE":
            column = sql.Identifier(first_column(superuser, table))
            statement = sql.SQL("UPDATE {} SET {} = {}").format(name, column, column)
        elif action == "DELETE":
            statement = sql.SQL("DELETE FROM {}").format(name)
        else:
            statement = sql.SQL("TRUNCATE {}").format(name)
        with pytest.raises(InsufficientPrivilege):
            backup.execute(statement)


def test_backup_has_execute_on_no_app_function(superuser: psycopg.Connection) -> None:
    executable = catalog.names(
        superuser,
        b"""
        SELECT p.oid::regprocedure::text FROM pg_proc p
        WHERE p.pronamespace = 'app'::regnamespace
          AND has_function_privilege('journey_backup', p.oid, 'EXECUTE')
        """,
    )

    assert catalog.functions(superuser), "no app functions found"
    assert executable == set()


def test_backup_cannot_call_an_app_function(backup: psycopg.Connection) -> None:
    with pytest.raises(InsufficientPrivilege):
        backup.execute("SELECT app.current_user_id()")


def test_role_rules_pass_on_the_migrated_database(superuser: psycopg.Connection) -> None:
    assert catalog.role_violations(superuser) == set()


def test_role_rules_fail_after_granting_owner_to_backup(
    rolled_back: psycopg.Connection,
) -> None:
    rolled_back.execute("GRANT journey_owner TO journey_backup")

    violations = catalog.role_violations(rolled_back)

    assert any(v.startswith("unexpected_membership: journey_backup") for v in violations)


def test_role_rules_fail_while_journey_restore_exists(rolled_back: psycopg.Connection) -> None:
    rolled_back.execute("CREATE ROLE journey_restore")

    violations = catalog.role_violations(rolled_back)

    assert any(v.startswith("restore_role_exists") for v in violations)


def test_a_database_without_schema_app_is_a_violation(rolled_back: psycopg.Connection) -> None:
    # The wrong database (neondb instead of journey) would otherwise pass every rule
    rolled_back.execute("ALTER SCHEMA app RENAME TO app_elsewhere")

    assert "missing_schema: app" in catalog.role_violations(rolled_back)


def test_backup_with_create_on_schema_app_is_a_violation(rolled_back: psycopg.Connection) -> None:
    rolled_back.execute("GRANT CREATE ON SCHEMA app TO journey_backup")

    assert "backup_can_write: schema app" in catalog.role_violations(rolled_back)


def test_backup_with_trigger_on_a_table_is_a_violation(rolled_back: psycopg.Connection) -> None:
    rolled_back.execute("GRANT TRIGGER ON app.entries TO journey_backup")

    assert "backup_can_write: entries" in catalog.role_violations(rolled_back)


def run_manifest() -> list[dict[str, object]]:
    """manifest.sql as backup.sh runs it: journey_backup, in one read-only snapshot."""
    params = conninfo_to_dict(require_test_database(os.environ["JOURNEY_TEST_BACKUP_URL"]))
    password = params.pop("password", None)
    env = dict(os.environ)
    if password is not None:
        env["PGPASSWORD"] = str(password)  # never on the command line
    script = (
        "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n" + MANIFEST.read_text() + "\nCOMMIT;\n"
    )
    result = subprocess.run(
        [
            "psql",
            make_conninfo("", **params),
            "--no-psqlrc",
            "--quiet",
            "--no-align",
            "--tuples-only",
            "--set",
            "ON_ERROR_STOP=1",
        ],
        input=script,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines: list[dict[str, object]] = []
    for line in result.stdout.splitlines():
        if line.strip():
            parsed: object = json.loads(line)
            assert isinstance(parsed, dict), line
            lines.append(cast(dict[str, object], parsed))
    return lines


def study_note_bodies(lines: list[dict[str, object]]) -> dict[str, object]:
    found = [line for line in lines if line.get("check") == "study_note_bodies"]
    assert len(found) == 1, f"expected one study_note_bodies line, got {found}"
    return found[0]


def expected_note_bodies(superuser: psycopg.Connection) -> tuple[int, str]:
    row = superuser.execute(
        """
        SELECT count(*)::int,
          md5(coalesce(
            string_agg(id::text || ':' || md5(body), E'\\n' ORDER BY id::text COLLATE "C"),
            ''))
        FROM app.study_notes
        """
    ).fetchone()
    assert row is not None
    return int(row[0]), str(row[1])


@pytest.mark.parametrize("table", STUDY_TABLES)
def test_backup_reads_every_study_row_of_both_users(
    filled: Tenants, superuser: psycopg.Connection, backup: psycopg.Connection, table: str
) -> None:
    users = [filled.a.id, filled.b.id]
    expected = rows_per_user(superuser, table, users)

    assert set(expected) == set(users), f"no rows of both users in {table}"
    assert rows_per_user(backup, table, users) == expected


def test_backup_sees_archived_topics_trashed_notes_and_notes_in_archived_topics(
    filled_data: Filled, backup: psycopg.Connection
) -> None:
    for data in (filled_data.a, filled_data.b):
        topics = backup.execute(
            "SELECT id FROM app.study_topics WHERE id = ANY(%s)",
            ([data.topic, data.archived_topic],),
        ).fetchall()
        notes = backup.execute(
            "SELECT id FROM app.study_notes WHERE id = ANY(%s)",
            ([data.note, data.archived_note, data.trashed_note],),
        ).fetchall()

        assert {row[0] for row in topics} == {data.topic, data.archived_topic}
        assert {row[0] for row in notes} == {data.note, data.archived_note, data.trashed_note}


@pytest.mark.parametrize("table", STUDY_TABLES)
@pytest.mark.parametrize("action", ["INSERT", "UPDATE", "DELETE", "TRUNCATE"])
def test_backup_cannot_write_the_study_tables(
    superuser: psycopg.Connection, backup: psycopg.Connection, table: str, action: str
) -> None:
    name = sql.Identifier("app", table)
    statement: sql.Composed
    if action == "INSERT":
        statement = sql.SQL("INSERT INTO {} DEFAULT VALUES").format(name)
    elif action == "UPDATE":
        column = sql.Identifier(first_column(superuser, table))
        statement = sql.SQL("UPDATE {} SET {} = {}").format(name, column, column)
    elif action == "DELETE":
        statement = sql.SQL("DELETE FROM {}").format(name)
    else:
        statement = sql.SQL("TRUNCATE {}").format(name)

    with pytest.raises(InsufficientPrivilege):
        backup.execute(statement)


@pytest.mark.parametrize("table", STUDY_TABLES)
def test_study_table_without_forced_rls_is_reported(
    rolled_back: psycopg.Connection, table: str
) -> None:
    assert table not in catalog.tables_without_isolation(rolled_back)
    rolled_back.execute(
        sql.SQL("ALTER TABLE {} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier("app", table))
    )

    assert table in catalog.tables_without_isolation(rolled_back)


def test_manifest_counts_every_note_body(
    filled_data: Filled, superuser: psycopg.Connection
) -> None:
    count, md5 = expected_note_bodies(superuser)
    assert count >= 6  # both users' live, archived-topic and trashed notes

    line = study_note_bodies(run_manifest())

    assert line == {"check": "study_note_bodies", "notes": count, "md5": md5}


def test_manifest_note_md5_changes_when_one_body_changes(
    filled_data: Filled, superuser: psycopg.Connection
) -> None:
    note = filled_data.b.trashed_note
    before = study_note_bodies(run_manifest())
    row = superuser.execute("SELECT body FROM app.study_notes WHERE id = %s", (note,)).fetchone()
    assert row is not None
    body = str(row[0])

    superuser.execute("UPDATE app.study_notes SET body = body || ' changed' WHERE id = %s", (note,))
    try:
        changed = expected_note_bodies(superuser)
        after = study_note_bodies(run_manifest())
    finally:
        superuser.execute("UPDATE app.study_notes SET body = %s WHERE id = %s", (body, note))

    assert after["notes"] == before["notes"]
    assert after["md5"] != before["md5"]
    assert (after["notes"], after["md5"]) == changed
