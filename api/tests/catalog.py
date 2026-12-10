"""Rules every object in schema app must follow. Each function returns the violations.

The rules themselves are api/backup/checks.sql, which just restore-test and the nightly backup
also run (spec 06), so the tests and the restore check cannot drift apart.
"""

from pathlib import Path

import psycopg
from psycopg import sql

type Conn = psycopg.Connection

CHECKS = Path(__file__).resolve().parents[1] / "backup" / "checks.sql"
ROLE_RULES = frozenset(
    {
        "missing_schema",
        "missing_role",
        "powerful_attribute",
        "unexpected_membership",
        "backup_cannot_read",
        "backup_can_write",
        "backup_can_execute",
        "restore_role_exists",
    }
)


def names(conn: Conn, query: bytes) -> set[str]:
    return {str(row[0]) for row in conn.execute(query)}


def violations(conn: Conn) -> set[tuple[str, str]]:
    """Every row of checks.sql: (rule, object)."""
    return {(str(rule), str(name)) for rule, name in conn.execute(CHECKS.read_bytes())}


def violations_of(conn: Conn, rule: str) -> set[str]:
    return {name for found, name in violations(conn) if found == rule}


def role_violations(conn: Conn) -> set[str]:
    """The role rules of checks.sql, as "rule: object"."""
    return {f"{rule}: {name}" for rule, name in violations(conn) if rule in ROLE_RULES}


def tables_without_isolation(conn: Conn) -> set[str]:
    return violations_of(conn, "tables_without_isolation")


def tables_open_to_api(conn: Conn) -> set[str]:
    return violations_of(conn, "tables_open_to_api")


def functions_taking_a_user_id(conn: Conn) -> set[str]:
    return violations_of(conn, "functions_taking_a_user_id")


def definers_without_search_path(conn: Conn) -> set[str]:
    return violations_of(conn, "definers_without_search_path")


def functions_open_to_public(conn: Conn) -> set[str]:
    return violations_of(conn, "functions_open_to_public")


def functions_open_to_api(conn: Conn) -> set[str]:
    return names(
        conn,
        b"""
        SELECT p.oid::regprocedure::text FROM pg_proc p
        WHERE p.pronamespace = 'app'::regnamespace
          AND has_function_privilege('journey_api', p.oid, 'EXECUTE')
        """,
    )


def objects_outside_app(conn: Conn) -> set[str]:
    """What a file that forgets the app. prefix would create, out of reach of the other rules."""
    return violations_of(conn, "objects_outside_app")


def objects_not_owned_by_owner(conn: Conn) -> set[str]:
    """A superuser's definer function would bypass even FORCE ROW LEVEL SECURITY."""
    return violations_of(conn, "objects_not_owned_by_owner")


def foreign_keys_across_tenants(conn: Conn) -> set[str]:
    """Keys between tenant tables that do not pair user_id with user_id."""
    return violations_of(conn, "foreign_keys_across_tenants")


def unique_across_tenants(conn: Conn) -> set[str]:
    """Unique indexes, primary keys aside, that do not start with user_id."""
    return violations_of(conn, "unique_across_tenants")


def functions(conn: Conn) -> set[str]:
    return names(
        conn,
        b"""
        SELECT p.oid::regprocedure::text FROM pg_proc p
        WHERE p.pronamespace = 'app'::regnamespace
        """,
    )


def trigger_functions(conn: Conn) -> dict[str, list[str]]:
    """The names of the triggers of each trigger function; a function can have none."""
    rows = conn.execute(
        b"""
        SELECT p.oid::regprocedure::text,
          ARRAY(
            SELECT t.tgname::text FROM pg_trigger t WHERE t.tgfoid = p.oid AND NOT t.tgisinternal
          )
        FROM pg_proc p
        WHERE p.pronamespace = 'app'::regnamespace AND p.prorettype = 'trigger'::regtype
        """
    )
    return {row[0]: row[1] for row in rows}


def tables_with_a_user(conn: Conn) -> set[str]:
    return names(
        conn,
        b"""
        SELECT c.relname FROM pg_class c
        JOIN pg_attribute a ON a.attrelid = c.oid
        WHERE c.relnamespace = 'app'::regnamespace
          AND c.relkind IN ('r', 'p')
          AND a.attname = 'user_id' AND NOT a.attisdropped
        """,
    )


def columns(conn: Conn, table: str) -> set[str]:
    rows = conn.execute(
        b"""
        SELECT a.attname FROM pg_attribute a
        WHERE a.attrelid = ('app.' || quote_ident(%s))::regclass
          AND a.attnum > 0 AND NOT a.attisdropped
        """,
        (table,),
    )
    return {str(row[0]) for row in rows}


def rows_of_user(conn: Conn, user_id: object) -> dict[str, int]:
    """The number of rows of one user in every table with a user_id, also a new one."""
    counts: dict[str, int] = {}
    for table in sorted(tables_with_a_user(conn)):
        statement = sql.SQL("SELECT count(*) FROM app.{} WHERE user_id = %s").format(
            sql.Identifier(table)
        )
        row = conn.execute(statement, (user_id,)).fetchone()
        assert row is not None
        counts[table] = int(row[0])
    return counts
