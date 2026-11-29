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
          AND c.relname NOT IN ('users', 'sessions')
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
              'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')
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
