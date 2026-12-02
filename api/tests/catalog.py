"""Rules every object in schema app must follow. Each function returns the violations."""

import psycopg

type Conn = psycopg.Connection


def names(conn: Conn, query: bytes) -> set[str]:
    return {str(row[0]) for row in conn.execute(query)}


def tables_without_isolation(conn: Conn) -> set[str]:
    # Materialized views count: they cannot have RLS
    return names(
        conn,
        b"""
        SELECT c.relname FROM pg_class c
        WHERE c.relnamespace = 'app'::regnamespace
          AND c.relkind IN ('r', 'p', 'm', 'f')
          AND c.relname NOT IN ('users', 'sessions', 'login_attempts')
          AND NOT (
            c.relrowsecurity AND c.relforcerowsecurity
            AND (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid) = 1
            AND EXISTS (
              SELECT 1 FROM pg_policy p
              WHERE p.polrelid = c.oid
                AND p.polname = 'tenant_isolation'
                AND p.polpermissive AND p.polcmd = '*' AND p.polroles = '{0}'
                AND pg_get_expr(p.polqual, c.oid) = '(user_id = app.current_user_id())'
                AND pg_get_expr(p.polwithcheck, c.oid) = '(user_id = app.current_user_id())'
            )
          )
        """,
    )


def tables_open_to_api(conn: Conn) -> set[str]:
    return names(
        conn,
        b"""
        SELECT c.relname FROM pg_class c
        WHERE c.relnamespace = 'app'::regnamespace
          AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
          AND (
            has_table_privilege('journey_api', c.oid,
              'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER, MAINTAIN')
            OR has_any_column_privilege('journey_api', c.oid,
              'SELECT, INSERT, UPDATE, REFERENCES')
          )
        """,
    )


def functions_taking_a_user_id(conn: Conn) -> set[str]:
    return names(
        conn,
        b"""
        SELECT p.proname FROM pg_proc p
        WHERE p.pronamespace = 'app'::regnamespace
          AND pg_get_function_identity_arguments(p.oid) ~* 'user_?id'
        """,
    )


def definers_without_search_path(conn: Conn) -> set[str]:
    return names(
        conn,
        b"""
        SELECT p.proname FROM pg_proc p
        WHERE p.pronamespace = 'app'::regnamespace
          AND p.prosecdef
          AND p.proconfig IS DISTINCT FROM ARRAY['search_path=app, pg_temp']
        """,
    )


def functions_open_to_public(conn: Conn) -> set[str]:
    return names(
        conn,
        b"""
        SELECT p.proname
        FROM pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
        WHERE p.pronamespace = 'app'::regnamespace AND a.grantee = 0
        """,
    )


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
    return names(
        conn,
        b"""
        SELECT c.relname FROM pg_class c
        WHERE c.relnamespace = 'public'::regnamespace
          AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
          AND c.relname <> 'alembic_version'
        UNION ALL
        SELECT p.proname FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace
        """,
    )


def objects_not_owned_by_owner(conn: Conn) -> set[str]:
    """A superuser's definer function would bypass even FORCE ROW LEVEL SECURITY."""
    return names(
        conn,
        b"""
        SELECT c.relname FROM pg_class c
        WHERE c.relnamespace = 'app'::regnamespace AND c.relowner <> 'journey_owner'::regrole
        UNION ALL
        SELECT p.proname FROM pg_proc p
        WHERE p.pronamespace = 'app'::regnamespace AND p.proowner <> 'journey_owner'::regrole
        """,
    )


def foreign_keys_across_tenants(conn: Conn) -> set[str]:
    """Keys between tenant tables that do not pair user_id with user_id."""
    return names(
        conn,
        b"""
        SELECT k.conrelid::regclass::text || '.' || k.conname FROM pg_constraint k
        WHERE k.contype = 'f'
          AND k.connamespace = 'app'::regnamespace
          AND k.confrelid NOT IN ('app.users'::regclass, 'app.sessions'::regclass)
          AND NOT EXISTS (
            SELECT 1 FROM unnest(k.conkey, k.confkey) AS pair (child, parent)
            JOIN pg_attribute c ON c.attrelid = k.conrelid AND c.attnum = pair.child
            JOIN pg_attribute p ON p.attrelid = k.confrelid AND p.attnum = pair.parent
            WHERE c.attname = 'user_id' AND p.attname = 'user_id'
          )
        """,
    )


def unique_across_tenants(conn: Conn) -> set[str]:
    """Unique indexes, primary keys aside, that do not start with user_id."""
    return names(
        conn,
        b"""
        SELECT i.indexrelid::regclass::text FROM pg_index i
        JOIN pg_class c ON c.oid = i.indrelid
        LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = i.indkey[0]
        WHERE c.relnamespace = 'app'::regnamespace
          AND c.relname NOT IN ('users', 'sessions')
          AND i.indisunique AND NOT i.indisprimary
          AND a.attname IS DISTINCT FROM 'user_id'
        """,
    )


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
