#!/usr/bin/env bash
# Creates the roles and databases. Runs as the superuser and is safe to rerun.
# Docker runs it only on an empty volume; after editing it, run:
#   docker compose exec db bash /docker-entrypoint-initdb.d/00_roles.sh
# Connects through PG* variables; without them, over the local socket.
set -eo pipefail

: "${JOURNEY_OWNER_PASSWORD:?must be set}"
: "${JOURNEY_API_PASSWORD:?must be set}"
export JOURNEY_OWNER_PASSWORD JOURNEY_API_PASSWORD

psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 \
  --username "${PGUSER:-${POSTGRES_USER:-postgres}}" --dbname postgres <<'SQL'
-- \getenv keeps the passwords out of the process list
\getenv owner_password JOURNEY_OWNER_PASSWORD
\getenv api_password JOURNEY_API_PASSWORD

SELECT format('CREATE ROLE %I', name)
FROM unnest(ARRAY['journey_owner', 'journey_api']) AS name
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = name) \gexec

-- Always applied, so a rerun repairs drift and changes passwords
ALTER ROLE journey_owner
  LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'owner_password';
ALTER ROLE journey_api
  LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'api_password';

SELECT format('CREATE DATABASE %I OWNER journey_owner', name)
FROM unnest(ARRAY['journey', 'journey_test']) AS name
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = name) \gexec

REVOKE ALL ON DATABASE journey, journey_test FROM PUBLIC;
GRANT CONNECT ON DATABASE journey, journey_test TO journey_api;
SQL
