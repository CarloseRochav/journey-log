-- Every rule the database must follow, as one statement: each row is a violation (rule, object).
-- One source for three callers: the catalog tests (api/tests/catalog.py), just restore-test on
-- the restored database, and the nightly workflow against production (spec 06).
-- Names resolve with to_reg*, so a missing schema or role is a violation, never an error.

WITH
  app AS (SELECT to_regnamespace('app') AS oid),
  owner_role AS (SELECT to_regrole('journey_owner') AS oid),
  api_role AS (SELECT oid FROM pg_roles WHERE rolname = 'journey_api'),
  backup_role AS (SELECT oid FROM pg_roles WHERE rolname = 'journey_backup'),
  app_tables AS (
    SELECT c.oid, c.relname, c.relkind, c.relrowsecurity, c.relforcerowsecurity, c.relowner
    FROM pg_class c, app WHERE c.relnamespace = app.oid
  ),
  app_functions AS (
    SELECT p.* FROM pg_proc p, app WHERE p.pronamespace = app.oid
  )

-- Tenant tables: enabled and forced RLS with exactly the tenant_isolation policy.
-- Materialized views count: they cannot have RLS
SELECT 'tables_without_isolation' AS rule, c.relname::text AS object
FROM app_tables c
WHERE c.relkind IN ('r', 'p', 'm', 'f')
  AND c.relname NOT IN ('users', 'sessions', 'login_attempts', 'login_ip_attempts')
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

UNION ALL
SELECT 'tables_open_to_api', c.relname::text
FROM app_tables c, api_role a
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND (
    has_table_privilege(a.oid, c.oid,
      'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER, MAINTAIN')
    OR has_any_column_privilege(a.oid, c.oid, 'SELECT, INSERT, UPDATE, REFERENCES')
  )

UNION ALL
SELECT 'functions_taking_a_user_id', p.proname::text
FROM app_functions p
WHERE pg_get_function_identity_arguments(p.oid) ~* 'user_?id'

UNION ALL
SELECT 'definers_without_search_path', p.proname::text
FROM app_functions p
WHERE p.prosecdef AND p.proconfig IS DISTINCT FROM ARRAY['search_path=app, pg_temp']

UNION ALL
SELECT 'functions_open_to_public', p.proname::text
FROM app_functions p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
WHERE a.grantee = 0

-- What a file that forgets the app. prefix would create, out of reach of the other rules
UNION ALL
SELECT 'objects_outside_app', c.relname::text
FROM pg_class c
WHERE c.relnamespace = to_regnamespace('public')
  AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
  AND c.relname <> 'alembic_version'
UNION ALL
SELECT 'objects_outside_app', p.proname::text
FROM pg_proc p WHERE p.pronamespace = to_regnamespace('public')
  -- The functions of unaccent, which the bootstrap creates for app.study_unaccent (spec 07)
  AND NOT EXISTS (
    SELECT 1 FROM pg_depend d JOIN pg_extension e ON e.oid = d.refobjid
    WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid
      AND d.refclassid = 'pg_extension'::regclass AND d.deptype = 'e'
      AND e.extname = 'unaccent'
  )

-- A superuser's definer function would bypass even FORCE ROW LEVEL SECURITY
UNION ALL
SELECT 'objects_not_owned_by_owner', c.relname::text
FROM app_tables c, owner_role o WHERE c.relowner IS DISTINCT FROM o.oid
UNION ALL
SELECT 'objects_not_owned_by_owner', p.proname::text
FROM app_functions p, owner_role o WHERE p.proowner IS DISTINCT FROM o.oid

-- Keys between tenant tables that do not pair user_id with user_id
UNION ALL
SELECT 'foreign_keys_across_tenants', k.conrelid::regclass::text || '.' || k.conname
FROM pg_constraint k, app
WHERE k.contype = 'f'
  AND k.connamespace = app.oid
  -- coalesce: a NULL in NOT IN would switch the rule off when a table is missing
  AND k.confrelid NOT IN (coalesce(to_regclass('app.users'), 0), coalesce(to_regclass('app.sessions'), 0))
  AND NOT EXISTS (
    SELECT 1 FROM unnest(k.conkey, k.confkey) AS pair (child, parent)
    JOIN pg_attribute c ON c.attrelid = k.conrelid AND c.attnum = pair.child
    JOIN pg_attribute p ON p.attrelid = k.confrelid AND p.attnum = pair.parent
    WHERE c.attname = 'user_id' AND p.attname = 'user_id'
  )

-- Unique indexes, primary keys aside, that do not start with user_id
UNION ALL
SELECT 'unique_across_tenants', i.indexrelid::regclass::text
FROM pg_index i
JOIN app_tables c ON c.oid = i.indrelid
LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = i.indkey[0]
WHERE c.relname NOT IN ('users', 'sessions')
  AND i.indisunique AND NOT i.indisprimary
  AND a.attname IS DISTINCT FROM 'user_id'

-- Without schema app every rule above finds nothing: the wrong database must not look clean
UNION ALL
SELECT 'missing_schema', 'app' FROM app WHERE app.oid IS NULL

-- Roles. The owner and the API: no powerful attribute and no membership
UNION ALL
SELECT 'missing_role', name
FROM unnest(ARRAY['journey_owner', 'journey_api', 'journey_backup']) AS name
WHERE NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname = name)

UNION ALL
SELECT 'powerful_attribute', r.rolname::text
FROM pg_roles r
WHERE r.rolname IN ('journey_owner', 'journey_api')
  AND (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)

-- The dump role: LOGIN and BYPASSRLS, nothing else
UNION ALL
SELECT 'powerful_attribute', r.rolname::text
FROM pg_roles r
WHERE r.rolname = 'journey_backup'
  AND (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication
       OR NOT r.rolbypassrls OR NOT r.rolcanlogin)

UNION ALL
SELECT 'unexpected_membership', m.rolname || ' in ' || g.rolname
FROM pg_auth_members am
JOIN pg_roles m ON m.oid = am.member
JOIN pg_roles g ON g.oid = am.roleid
WHERE m.rolname IN ('journey_owner', 'journey_api')
   OR (m.rolname = 'journey_backup' AND g.rolname <> 'pg_read_all_data')

UNION ALL
SELECT 'backup_cannot_read', c.relname::text
FROM app_tables c, backup_role b
WHERE c.relkind IN ('r', 'p', 'm', 'f')
  AND NOT has_table_privilege(b.oid, c.oid, 'SELECT')

UNION ALL
SELECT 'backup_can_write', c.relname::text
FROM app_tables c, backup_role b
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
  -- TRIGGER lets the role attach a trigger that changes later writes
  AND (has_table_privilege(b.oid, c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER')
       OR has_any_column_privilege(b.oid, c.oid, 'INSERT, UPDATE'))
-- UPDATE on a sequence lets setval change it, USAGE lets nextval advance it
UNION ALL
SELECT 'backup_can_write', c.relname::text
FROM app_tables c, backup_role b
WHERE c.relkind = 'S' AND has_sequence_privilege(b.oid, c.oid, 'UPDATE, USAGE')
UNION ALL
SELECT 'backup_can_write', 'schema app'
FROM app, backup_role b
WHERE app.oid IS NOT NULL AND has_schema_privilege(b.oid, app.oid, 'CREATE')

UNION ALL
SELECT 'backup_can_execute', p.proname::text
FROM app_functions p, backup_role b
WHERE has_function_privilege(b.oid, p.oid, 'EXECUTE')

-- Exists only during a restore; after it, and in production, it must be gone
UNION ALL
SELECT 'restore_role_exists', r.rolname::text
FROM pg_roles r WHERE r.rolname = 'journey_restore'
