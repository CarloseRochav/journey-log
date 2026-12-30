from collections.abc import Callable, Iterator
from uuid import UUID

import psycopg
import pytest
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege

import catalog
from conftest import Tenant, Tenants, TestDatabase
from database import API_DIR, TEST_DATABASE

TEMPLATE = (API_DIR / "sql" / "templates" / "tenant_table.sql").read_text(encoding="utf-8")

# probe_insert takes a user id on purpose: it plays a function with a bug
PROBE_FUNCTIONS = b"""
CREATE FUNCTION app.probe_add() RETURNS uuid
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
AS 'INSERT INTO app.probe DEFAULT VALUES RETURNING id';

CREATE FUNCTION app.probe_list() RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp
AS 'SELECT id FROM app.probe';

CREATE FUNCTION app.probe_touch(p_id uuid) RETURNS SETOF uuid
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
AS 'UPDATE app.probe SET id = id WHERE id = p_id RETURNING id';

CREATE FUNCTION app.probe_delete(p_id uuid) RETURNS SETOF uuid
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
AS 'DELETE FROM app.probe WHERE id = p_id RETURNING id';

CREATE FUNCTION app.probe_insert(p_user_id uuid) RETURNS uuid
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
AS 'INSERT INTO app.probe (user_id) VALUES (p_user_id) RETURNING id';

CREATE FUNCTION app.probe_give(p_user_id uuid) RETURNS SETOF uuid
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
AS 'UPDATE app.probe SET user_id = p_user_id RETURNING id';

CREATE FUNCTION app.probe_child_add(p_id uuid) RETURNS uuid
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = app, pg_temp
AS 'INSERT INTO app.probe_child (probe_id) VALUES (p_id) RETURNING id';

GRANT EXECUTE ON FUNCTION app.probe_add(), app.probe_list(), app.probe_touch(uuid),
  app.probe_delete(uuid), app.probe_insert(uuid), app.probe_give(uuid),
  app.probe_child_add(uuid) TO journey_api;
"""


def tenant_table(name: str) -> bytes:
    return TEMPLATE.replace("__table__", name).encode()


@pytest.fixture
def transaction(migrated_db: TestDatabase) -> Iterator[psycopg.Connection]:
    """The owner, in a transaction that is rolled back."""
    with psycopg.connect(migrated_db.owner_url) as conn:
        yield conn
        conn.rollback()


# --- The rules hold for everything in schema app ---


def test_catalog_has_no_violations(owner: psycopg.Connection) -> None:
    assert catalog.tables_without_isolation(owner) == set()
    assert catalog.tables_open_to_api(owner) == set()
    assert catalog.functions_taking_a_user_id(owner) == set()
    assert catalog.definers_without_search_path(owner) == set()
    assert catalog.functions_open_to_public(owner) == set()
    assert catalog.objects_outside_app(owner) == set()
    assert catalog.objects_not_owned_by_owner(owner) == set()
    assert catalog.foreign_keys_across_tenants(owner) == set()
    assert catalog.unique_across_tenants(owner) == set()


def test_api_can_execute_only_these_functions(owner: psycopg.Connection) -> None:
    assert catalog.functions_open_to_api(owner) == {
        "app.abstinence_runs(uuid)",
        "app.abstinence_status(uuid)",
        "app.entries_list(date,date,text,jsonb,integer)",
        "app.entry_create(jsonb)",
        "app.entry_delete(uuid)",
        "app.entry_get(uuid)",
        "app.entry_log(jsonb)",
        "app.entry_log_get(date)",
        "app.entry_revisions_list(uuid)",
        "app.entry_update(uuid,jsonb)",
        "app.export_user_data()",
        "app.health_check()",
        "app.kpi_create(jsonb)",
        "app.kpi_delete(uuid)",
        "app.kpi_status(uuid,date)",
        "app.kpi_update(uuid,jsonb)",
        "app.kpis_list()",
        "app.lapse_create(uuid,jsonb)",
        "app.lapse_undo(uuid)",
        "app.lapse_unvoid(uuid)",
        "app.lapse_update(uuid,jsonb)",
        "app.lapse_void(uuid,text)",
        "app.lapses_list(uuid,boolean)",
        "app.login_attempt_start(text)",
        "app.login_ip_attempt_start(bytea)",
        "app.metric_archive(uuid,boolean)",
        "app.metric_define(jsonb)",
        "app.metric_series(uuid,text,date,date,text)",
        "app.metric_streak(uuid,numeric)",
        "app.metric_summary(uuid,date,date)",
        "app.metric_update(uuid,jsonb)",
        "app.metrics_list(boolean)",
        "app.period_compare(uuid,text,date,text)",
        "app.session_create(bytea)",
        "app.session_delete(bytea)",
        "app.session_get(bytea)",
        "app.study_note_get(uuid)",
        "app.study_note_restore(uuid)",
        "app.study_note_save(jsonb)",
        "app.study_note_trash(uuid)",
        "app.study_notes_list(uuid,boolean,jsonb,integer)",
        "app.study_notes_trash_list(jsonb,integer)",
        "app.study_log(date,date)",
        "app.study_search(text,uuid,integer)",
        "app.study_streak()",
        "app.study_topic_archive(uuid)",
        "app.study_topic_create(jsonb)",
        "app.study_topic_delete(uuid)",
        "app.study_topic_move(uuid,uuid,integer)",
        "app.study_topic_restore(uuid)",
        "app.study_topic_update(uuid,jsonb)",
        "app.study_topics_tree(boolean)",
        "app.study_week_totals(date,date)",
        "app.tags_list()",
        "app.tracker_create(jsonb)",
        "app.tracker_update(uuid,jsonb)",
        "app.trackers_list()",
        "app.user_get_by_email(text)",
    }


# --- Each rule catches what it is for; without tenant tables it would pass anyway ---


@pytest.mark.parametrize(
    "change",
    [
        "ALTER TABLE app.probe DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE app.probe NO FORCE ROW LEVEL SECURITY",
        "DROP POLICY tenant_isolation ON app.probe",
        "ALTER POLICY tenant_isolation ON app.probe USING (true)",
        "ALTER POLICY tenant_isolation ON app.probe WITH CHECK (true)",
        "ALTER POLICY tenant_isolation ON app.probe TO journey_owner",
        "ALTER POLICY tenant_isolation ON app.probe RENAME TO other",
        "CREATE POLICY extra ON app.probe USING (true)",
        "CREATE MATERIALIZED VIEW app.probe_view AS SELECT * FROM app.probe",
    ],
)
def test_weakened_isolation_is_found(transaction: psycopg.Connection, change: str) -> None:
    transaction.execute(tenant_table("probe"))
    assert catalog.tables_without_isolation(transaction) == set()

    transaction.execute(change.encode())

    assert len(catalog.tables_without_isolation(transaction)) == 1


@pytest.mark.parametrize(
    "grant",
    [
        "GRANT SELECT ON app.users TO journey_api",
        "GRANT SELECT ON app.users TO PUBLIC",
        "GRANT MAINTAIN ON app.users TO journey_api",
    ],
)
def test_table_grant_is_found(transaction: psycopg.Connection, grant: str) -> None:
    transaction.execute(grant.encode())

    assert catalog.tables_open_to_api(transaction) == {"users"}


def test_column_grant_is_found(transaction: psycopg.Connection) -> None:
    transaction.execute("GRANT SELECT (email) ON app.users TO journey_api")

    assert catalog.tables_open_to_api(transaction) == {"users"}


@pytest.mark.parametrize(
    ("check", "signature", "options"),
    [
        (catalog.functions_taking_a_user_id, "p_user_id uuid", ""),
        (catalog.functions_taking_a_user_id, "userid uuid", ""),
        (catalog.definers_without_search_path, "", "SECURITY DEFINER"),
        (
            catalog.definers_without_search_path,
            "",
            "SECURITY DEFINER SET search_path = app, public",
        ),
    ],
)
def test_wrong_function_is_found(
    transaction: psycopg.Connection,
    check: Callable[[psycopg.Connection], set[str]],
    signature: str,
    options: str,
) -> None:
    transaction.execute(
        f"CREATE FUNCTION app.probe({signature}) RETURNS int"
        f" LANGUAGE sql {options} AS 'SELECT 1'".encode()
    )

    assert check(transaction) == {"probe"}


def test_public_execute_is_found(transaction: psycopg.Connection) -> None:
    transaction.execute("CREATE FUNCTION app.probe() RETURNS int LANGUAGE sql AS 'SELECT 1'")
    assert catalog.functions_open_to_public(transaction) == set()

    transaction.execute("GRANT EXECUTE ON FUNCTION app.probe() TO PUBLIC")

    assert catalog.functions_open_to_public(transaction) == {"probe"}
    assert "app.probe()" in catalog.functions_open_to_api(transaction)


@pytest.mark.parametrize(
    "create",
    [
        "CREATE TABLE public.probe (id int)",
        "CREATE FUNCTION public.probe() RETURNS int LANGUAGE sql AS 'SELECT 1'",
    ],
)
def test_object_outside_app_is_found(transaction: psycopg.Connection, create: str) -> None:
    transaction.execute(create.encode())

    assert catalog.objects_outside_app(transaction) == {"probe"}


def test_unaccent_is_installed_in_public(owner: psycopg.Connection) -> None:
    """By the bootstrap, as the owner cannot; app.study_unaccent names schema public."""
    rows = owner.execute(
        "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace"
        " WHERE e.extname = 'unaccent'"
    ).fetchall()

    assert rows == [("public",)]


def test_functions_of_unaccent_are_not_objects_outside_app(owner: psycopg.Connection) -> None:
    members = catalog.names(
        owner,
        b"""
        SELECT p.proname FROM pg_proc p
        JOIN pg_depend d ON d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e'
        JOIN pg_extension e ON e.oid = d.refobjid AND e.extname = 'unaccent'
        WHERE p.pronamespace = 'public'::regnamespace
        """,
    )

    assert "unaccent" in members
    assert catalog.objects_outside_app(owner) & members == set()


@pytest.mark.parametrize(
    "create",
    [
        # The exemption is the extension's members, not their names
        "CREATE FUNCTION public.unaccent(int) RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "CREATE FUNCTION public.unaccent_init() RETURNS int LANGUAGE sql AS 'SELECT 1'",
    ],
)
def test_function_beside_unaccent_is_outside_app(
    transaction: psycopg.Connection, create: str
) -> None:
    transaction.execute(create.encode())

    name = create.split("public.")[1].split("(")[0]
    assert catalog.objects_outside_app(transaction) == {name}


@pytest.mark.parametrize(
    "create",
    [
        "CREATE TABLE app.probe ()",
        "CREATE FUNCTION app.probe() RETURNS int LANGUAGE sql AS 'SELECT 1'",
    ],
)
def test_wrong_owner_is_found(migrated_db: TestDatabase, create: str) -> None:
    with psycopg.connect(migrated_db.superuser_url, dbname=TEST_DATABASE) as conn:
        conn.execute(create.encode())

        assert catalog.objects_not_owned_by_owner(conn) == {"probe"}
        conn.rollback()


def test_plain_foreign_key_is_found(transaction: psycopg.Connection) -> None:
    transaction.execute(tenant_table("probe"))
    transaction.execute(tenant_table("probe_child"))
    assert catalog.foreign_keys_across_tenants(transaction) == set()

    transaction.execute(
        "ALTER TABLE app.probe_child ADD probe_id uuid,"
        " ADD CONSTRAINT plain FOREIGN KEY (probe_id) REFERENCES app.probe"
    )

    assert catalog.foreign_keys_across_tenants(transaction) == {"app.probe_child.plain"}


@pytest.mark.parametrize("key", ["name", "lower(name)", "name, user_id"])
def test_shared_unique_index_is_found(transaction: psycopg.Connection, key: str) -> None:
    transaction.execute(tenant_table("probe"))
    transaction.execute("ALTER TABLE app.probe ADD name text")
    transaction.execute("CREATE UNIQUE INDEX ON app.probe (user_id, name)")
    assert catalog.unique_across_tenants(transaction) == set()

    transaction.execute(f"CREATE UNIQUE INDEX shared ON app.probe ({key})".encode())

    assert catalog.unique_across_tenants(transaction) == {"app.shared"}


# --- The template isolates a table ---


@pytest.fixture
def probe(owner: psycopg.Connection, tenants: Tenants) -> Iterator[Tenants]:
    """Tables made from the template, with functions that filter nothing themselves."""
    with owner.transaction():
        owner.execute(tenant_table("probe"))
        owner.execute(tenant_table("probe_child"))
        owner.execute(
            "ALTER TABLE app.probe_child ADD probe_id uuid NOT NULL,"
            " ADD FOREIGN KEY (user_id, probe_id) REFERENCES app.probe (user_id, id)"
        )
        owner.execute(PROBE_FUNCTIONS)
    yield tenants
    with owner.transaction():
        for row in owner.execute(
            "SELECT oid::regprocedure::text FROM pg_proc"
            " WHERE pronamespace = 'app'::regnamespace AND proname LIKE 'probe%'"
        ).fetchall():
            owner.execute(f"DROP FUNCTION {row[0]}".encode())
        owner.execute("DROP TABLE app.probe_child, app.probe")


def ids(conn: psycopg.Connection, query: bytes, *args: UUID) -> list[UUID]:
    return [row[0] for row in conn.execute(query, args)]


def add(tenants: Tenants, tenant: Tenant) -> UUID:
    with tenants.as_user(tenant) as conn:
        return ids(conn, b"SELECT app.probe_add()")[0]


def test_template_follows_the_rules(probe: Tenants, owner: psycopg.Connection) -> None:
    assert catalog.tables_without_isolation(owner) == set()
    assert catalog.tables_open_to_api(owner) == set()
    assert catalog.foreign_keys_across_tenants(owner) == set()
    assert catalog.unique_across_tenants(owner) == set()


def test_users_see_only_their_own_rows(probe: Tenants) -> None:
    of_a, of_b = add(probe, probe.a), add(probe, probe.b)

    with probe.as_user(probe.a) as conn:
        assert ids(conn, b"SELECT app.probe_list()") == [of_a]
    with probe.as_user(probe.b) as conn:
        assert ids(conn, b"SELECT app.probe_list()") == [of_b]


@pytest.mark.parametrize("function", ["probe_touch", "probe_delete"])
def test_users_change_only_their_own_rows(probe: Tenants, function: str) -> None:
    of_a = add(probe, probe.a)
    query = f"SELECT app.{function}(%s)".encode()

    with probe.as_user(probe.b) as conn:
        assert ids(conn, query, of_a) == []
    with probe.as_user(probe.a) as conn:
        assert ids(conn, b"SELECT app.probe_list()") == [of_a]
        assert ids(conn, query, of_a) == [of_a]


def test_users_cannot_insert_for_another(probe: Tenants) -> None:
    with (
        probe.as_user(probe.b) as conn,
        pytest.raises(InsufficientPrivilege, match="row-level security"),
    ):
        conn.execute("SELECT app.probe_insert(%s)", (probe.a.id,))


def test_users_cannot_give_rows_away(probe: Tenants) -> None:
    add(probe, probe.b)

    with (
        probe.as_user(probe.b) as conn,
        pytest.raises(InsufficientPrivilege, match="row-level security"),
    ):
        conn.execute("SELECT app.probe_give(%s)", (probe.a.id,))


def test_users_cannot_reference_rows_of_another(probe: Tenants) -> None:
    of_a, of_b = add(probe, probe.a), add(probe, probe.b)

    with probe.as_user(probe.b) as conn:
        conn.execute("SELECT app.probe_child_add(%s)", (of_b,))
        with pytest.raises(ForeignKeyViolation):
            conn.execute("SELECT app.probe_child_add(%s)", (of_a,))


def test_without_a_user_there_are_no_rows(probe: Tenants, api: psycopg.Connection) -> None:
    add(probe, probe.a)

    assert ids(api, b"SELECT app.probe_list()") == []
    with pytest.raises(InsufficientPrivilege, match="row-level security"):
        api.execute("SELECT app.probe_add()")


def test_the_user_is_gone_after_the_transaction(probe: Tenants, api: psycopg.Connection) -> None:
    of_a = add(probe, probe.a)

    with api.transaction():
        api.execute("SELECT set_config('app.user_id', %s, true)", (str(probe.a.id),))
        assert ids(api, b"SELECT app.probe_list()") == [of_a]

    # Postgres leaves an empty string behind, not null
    assert api.execute("SELECT current_setting('app.user_id')").fetchone() == ("",)
    assert ids(api, b"SELECT app.probe_list()") == []
