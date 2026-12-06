#!/usr/bin/env bash
# Creates the roles and databases. Runs as the superuser locally, or as the project's owner
# role on Neon, and is safe to rerun.
# Docker runs it only on an empty volume; after editing it, run:
#   docker compose exec db bash /docker-entrypoint-initdb.d/00_roles.sh
# Connects through PG* variables; without them, over the local socket. On Neon, PGDATABASE
# names the project's first database (neondb), since roles and databases are cluster-wide.
#
# JOURNEY_DATABASES: the databases to create, separated by spaces (default: journey journey_test).
# JOURNEY_RESTORE_PASSWORD: set only for a restore; creates journey_restore (spec 06).
set -eo pipefail

: "${JOURNEY_OWNER_PASSWORD:?must be set}"
: "${JOURNEY_API_PASSWORD:?must be set}"
: "${JOURNEY_BACKUP_PASSWORD:?must be set}"
JOURNEY_DATABASES=${JOURNEY_DATABASES:-journey journey_test}
JOURNEY_RESTORE_PASSWORD=${JOURNEY_RESTORE_PASSWORD:-}
export JOURNEY_OWNER_PASSWORD JOURNEY_API_PASSWORD JOURNEY_BACKUP_PASSWORD \
  JOURNEY_DATABASES JOURNEY_RESTORE_PASSWORD

psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 \
  --username "${PGUSER:-${POSTGRES_USER:-postgres}}" --dbname "${PGDATABASE:-postgres}" <<'SQL'
-- \getenv keeps the passwords out of the process list
\getenv owner_password JOURNEY_OWNER_PASSWORD
\getenv api_password JOURNEY_API_PASSWORD
\getenv backup_password JOURNEY_BACKUP_PASSWORD
\getenv restore_password JOURNEY_RESTORE_PASSWORD
\getenv databases JOURNEY_DATABASES

-- A non-superuser (Neon's project owner) that creates a role may only administer it; it must
-- also act as journey_owner to create its database and grant on it (Postgres 16 and later)
SET createrole_self_grant = 'set, inherit';

SELECT format('CREATE ROLE %I', name)
FROM unnest(ARRAY['journey_owner', 'journey_api', 'journey_backup']) AS name
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = name) \gexec

-- Only a superuser may name SUPERUSER or REPLICATION, even to turn them off (Neon has none)
SELECT CASE WHEN rolsuper THEN 'NOSUPERUSER NOREPLICATION' ELSE '' END AS nosuper,
  NOT rolsuper AS delegated
FROM pg_roles WHERE rolname = current_user \gset

-- Roles made by an earlier run, before the setting above
\if :delegated
GRANT journey_owner TO CURRENT_USER WITH INHERIT TRUE, SET TRUE;
\endif

-- Always applied, so a rerun repairs drift and changes passwords
ALTER ROLE journey_owner
  LOGIN :nosuper NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'owner_password';
ALTER ROLE journey_api
  LOGIN :nosuper NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'api_password';
-- Reads every row for pg_dump, under FORCE ROW LEVEL SECURITY; writes and executes nothing
ALTER ROLE journey_backup
  LOGIN :nosuper NOCREATEDB NOCREATEROLE BYPASSRLS PASSWORD :'backup_password';
GRANT pg_read_all_data TO journey_backup;

-- Exists only during a restore: loads rows under FORCE RLS and applies the dump's owners
SELECT :'restore_password' <> '' AS restoring \gset
\if :restoring
SELECT 'CREATE ROLE journey_restore'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'journey_restore') \gexec
ALTER ROLE journey_restore
  LOGIN :nosuper NOCREATEDB NOCREATEROLE BYPASSRLS PASSWORD :'restore_password';
GRANT journey_owner TO journey_restore;
\endif

SELECT format('CREATE DATABASE %I OWNER journey_owner', name)
FROM unnest(string_to_array(btrim(:'databases'), ' ')) AS name
WHERE name <> '' AND NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = name) \gexec

SELECT format(
  'REVOKE ALL ON DATABASE %1$I FROM PUBLIC; GRANT CONNECT ON DATABASE %1$I TO journey_api, journey_backup',
  name)
FROM unnest(string_to_array(btrim(:'databases'), ' ')) AS name
WHERE name <> '' \gexec
SQL

# Extensions, which the owner role does not create, in every database: unaccent for the search
# of study notes (spec 07). Schema public, as app.study_unaccent names it. pg_dump leaves
# extensions out, so a restore relies on this too.
for name in $JOURNEY_DATABASES; do
  psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 \
    --username "${PGUSER:-${POSTGRES_USER:-postgres}}" --dbname "$name" \
    --command 'CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public'
done
