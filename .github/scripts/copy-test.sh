#!/usr/bin/env bash
# Tests just copy-export and just copy-import end to end (spec 12, slice 01). Runs on the host,
# locally or in CI: from a scratch database journey_copy_test of the Compose db, never the
# journal, into throwaway servers, as postgres and as a plain role that owns its database.
#
#   bash .github/scripts/copy-test.sh
set -euo pipefail

cd "$(dirname "$0")/../.."
export DEV_UID=${DEV_UID:-$(id -u)}

scratch=journey_copy_test
owner_password=${JOURNEY_OWNER_PASSWORD:-dev}
backup_password=${JOURNEY_BACKUP_PASSWORD:-dev}
export JOURNEY_BACKUP_DATABASE_URL="postgresql://journey_backup@db:5432/$scratch"
export JOURNEY_MIGRATION_DATABASE_URL="postgresql://journey_owner:$owner_password@db:5432/$scratch"
unset JOURNEY_BACKUP_DB_PASSWORD PGPORT
export PGSSLMODE=disable
target_password=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')

work=$(mktemp -d)
file=""
failures=0
target=journey-copy-target-$$
old=journey-copy-old-$$
superuser() { docker compose exec -T db psql --no-psqlrc --quiet --no-align --tuples-only \
  --set ON_ERROR_STOP=1 --username postgres "$@"; }
cleanup() {
  status=$?
  [ -n "$file" ] && rm -f "$file"
  docker rm --force --volumes "$target" "$old" >/dev/null 2>&1 || true
  rm -rf "$work"
  superuser --dbname postgres --command "DROP DATABASE IF EXISTS $scratch WITH (FORCE)" \
    >/dev/null 2>&1 || true
  exit "$status"
}
trap cleanup EXIT

pass() { echo "ok   - $*"; }
fail() { echo "FAIL - $*"; failures=$((failures + 1)); }
equal() { if [ "$2" = "$3" ]; then pass "$1"; else fail "$1: expected '$3', got '$2'"; fi; }
# Every file, a partial one too
copies() { { find exports/copy -type f 2>/dev/null || true; } | wc -l; }

echo "# setup: $scratch at head with two users, and two empty servers"
docker run --detach --quiet --name "$target" --env POSTGRES_PASSWORD="$target_password" \
  postgres:17 >/dev/null
docker run --detach --quiet --name "$old" --env POSTGRES_PASSWORD="$target_password" \
  postgres:16 >/dev/null
docker compose up --build --wait --quiet-pull db >/dev/null 2>&1
docker compose exec -T --env PGOPTIONS="-c client_min_messages=warning" db \
  bash /docker-entrypoint-initdb.d/00_roles.sh
superuser --dbname postgres <<SQL >/dev/null
SET client_min_messages = warning;
DROP DATABASE IF EXISTS $scratch WITH (FORCE);
CREATE DATABASE $scratch OWNER journey_owner;
REVOKE ALL ON DATABASE $scratch FROM PUBLIC;
GRANT CONNECT ON DATABASE $scratch TO journey_api, journey_backup;
\connect $scratch
CREATE EXTENSION unaccent SCHEMA public;
SQL
docker compose run --build --quiet-build --rm --no-deps -T migrate \
  alembic upgrade head >"$work/out" 2>&1 || { cat "$work/out"; exit 1; }
# Neutral text; "copyprobe" must never be printed by either script
superuser --dbname "$scratch" <<'SQL' >/dev/null
SET ROLE journey_owner;
SELECT app.user_create('{"email": "a@copy-test.example", "password_hash": "x", "timezone": "Etc/UTC"}');
SELECT app.user_create('{"email": "b@copy-test.example", "password_hash": "x", "timezone": "Europe/Madrid"}');
RESET ROLE;
DO $$
DECLARE
  u record;
  topic uuid;
BEGIN
  FOR u IN SELECT id, split_part(email, '@', 1) AS who FROM app.users ORDER BY email LOOP
    PERFORM set_config('app.user_id', u.id::text, true);
    PERFORM app.entry_create(jsonb_build_object('entry_date', '2026-03-01',
      'title', 'copyprobe ' || u.who, 'tags', jsonb_build_array('work')));
    SELECT t.id INTO topic FROM app.study_topic_create('{"title": "Networking"}') t;
    PERFORM app.study_note_save(jsonb_build_object('topic_id', topic, 'body', 'copyprobe note'));
    INSERT INTO app.sessions (user_id, token_hash, expires_at)
      VALUES (u.id, sha256(u.who::bytea), now() + interval '1 day');
    INSERT INTO app.login_attempts VALUES (sha256(u.who::bytea), ARRAY[now()], now() + interval '1 day');
    INSERT INTO app.login_ip_attempts VALUES (sha256(u.who::bytea), ARRAY[now()], now() + interval '1 day');
  END LOOP;
END
$$;
SQL

echo "# copy-export"
before=$(copies)
if JOURNEY_BACKUP_DB_PASSWORD=wrong just copy-export >"$work/export-failed" 2>&1; then
  fail "copy-export succeeded with a wrong password"
else
  grep -q "password authentication failed" "$work/export-failed" \
    && pass "copy-export fails with a wrong password" \
    || { fail "copy-export failed for another reason"; cat "$work/export-failed"; }
fi
for url in "postgresql://journey_backup:se/cret@db/$scratch" \
  "postgresql://journey_backup@db/$scratch?sslmode=disable&password=secret"; do
  JOURNEY_BACKUP_DATABASE_URL=$url just copy-export >"$work/url" 2>&1 \
    && fail "a password in the URL was accepted" \
    || { grep -q "must not hold the password" "$work/url" && pass "a password in the URL is refused" \
      || { fail "a URL with a password failed for another reason"; cat "$work/url"; }; }
done
# A tar that writes half a file, then stops the script with a signal, as docker stop does
mkdir -p "$work/bin" backups exports
cat >"$work/bin/tar" <<'SH'
#!/bin/bash
while [ $# -gt 0 ]; do [ "$1" = --file ] && echo half >"$2" && echo "wrote half" >&2; shift; done
kill -TERM "$PPID"
SH
chmod 755 "$work" "$work/bin" "$work/bin/tar"
status=0
docker compose run --build --quiet-build --rm --no-deps -T --user "$(id -u):$(id -g)" \
  --volume "$PWD/exports:/exports" --volume "$work/bin:/fake:ro" backup \
  bash -c 'PATH=/fake:$PATH exec bash /opt/backup/copy-export.sh' >"$work/export-killed" 2>&1 || status=$?
if [ "$status" != 0 ] && grep -q "wrote half" "$work/export-killed"; then
  equal "an export killed while it writes leaves no file" "$(copies)" "$before"
else
  fail "the export was not killed while it wrote"; cat "$work/export-killed"
fi
if just copy-export >"$work/export" 2>"$work/export-err"; then
  file=$(tail -n 1 "$work/export")
  pass "copy-export succeeds"
else
  cat "$work/export-err"; echo "FAIL - copy-export"; exit 1
fi
equal "the file is private" "$(stat -c %a "$file")" 600
mkdir "$work/copy"
tar -xzf "$file" -C "$work/copy"
head -n 3 "$work/copy/dump.sql" | grep -q "^-- Alembic revision: [0-9]\{4\}$" \
  && pass "the dump starts with its revision" || fail "no revision in the dump's first lines"

# As postgres in the container, into one of its databases
in_target() { docker exec -i "$target" psql --no-psqlrc --quiet --no-align --tuples-only \
  --set ON_ERROR_STOP=1 --username "$1" --dbname "$2" "${@:3}"; }
for name in "$target" "$old"; do
  ready=false
  for _ in $(seq 60); do
    # Over TCP: the server of the image's first start listens on its socket only
    docker exec "$name" pg_isready --quiet --host 127.0.0.1 && { ready=true; break; }
    sleep 1
  done
  $ready || { echo "FAIL - $name did not start"; exit 1; }
done
in_target postgres postgres <<SQL
CREATE ROLE plain LOGIN PASSWORD '$target_password';
CREATE DATABASE copy_super;
CREATE DATABASE copy_plain OWNER plain;
CREATE DATABASE copy_broken OWNER plain;
CREATE DATABASE copy_edited;
SQL

# import <server> <role> <database> <file>
import() {
  PGHOST=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1") \
    PGUSER=$2 PGDATABASE=$3 PGPASSWORD=$target_password just copy-import "$4"
}
docker compose build --quiet backup

echo "# copy-import, and the files and servers it refuses"
# A dump that fails at its end, one with a changed row, and an archive without its manifest
mkdir "$work/broken" "$work/edited"
cp "$work"/copy/* "$work/broken"; echo "SELECT 'copyprobe'::int;" >>"$work/broken/dump.sql"
cp "$work"/copy/* "$work/edited"; sed -i 's/a@copy-test.example/z@copy-test.example/' "$work/edited/dump.sql"
tar -czf "$work/broken.tar.gz" -C "$work/broken" dump.sql manifest.jsonl
tar -czf "$work/edited.tar.gz" -C "$work/edited" dump.sql manifest.jsonl
tar -czf "$work/partial.tar.gz" -C "$work/copy" dump.sql
# Each has a database of its own, so they can run at once
pids=()
start() { # <label> <server> <role> <database> <file>
  local label=$1; shift
  ( status=0; import "$@" >"$work/$label.out" 2>&1 || status=$?; echo "$status" >"$work/$label.status" ) &
  pids+=($!)
}
start super "$target" postgres copy_super "$file"
start plain "$target" plain copy_plain "$file"
start broken "$target" plain copy_broken "$work/broken.tar.gz"
start edited "$target" postgres copy_edited "$work/edited.tar.gz"
start partial "$target" postgres postgres "$work/partial.tar.gz"
start old "$old" postgres postgres "$file"
wait "${pids[@]}"

refused() { # <label> <message> <description>
  if [ "$(cat "$work/$1.status")" != 0 ] && grep -q "$2" "$work/$1.out"; then pass "$3"
  else fail "$3"; cat "$work/$1.out"; fi
}
refused broken "does not load; the database is unchanged" "a dump that fails is refused"
# Its message quotes the value, which the last check looks for in every output
grep -q "^dump.sql, line [0-9]*: SQLSTATE 22P02$" "$work/broken.out" \
  && pass "its error is a line and a code" || { fail "no line and code"; cat "$work/broken.out"; }
refused edited "differs from the manifest: users" "a changed row fails on the manifest, naming users"
refused partial "lacks dump.sql or manifest.jsonl" "an archive without its manifest is refused"
refused old "PostgreSQL 16; the copy needs 17" "a server that is not 17 is refused"
untouched="SELECT to_regnamespace('app') IS NULL
  AND NOT EXISTS (SELECT FROM pg_extension WHERE extname = 'unaccent')"
equal "the failed load left nothing" "$(in_target postgres copy_broken --command "$untouched")" t
equal "nothing was written from the partial archive" \
  "$(in_target postgres postgres --command "$untouched")" t
equal "nothing was written to the 16" "$(docker exec "$old" psql --username postgres \
  --no-align --tuples-only --command "$untouched")" t

# RLS, per table with its policies: the same in the copy as in the source
rls="SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, p.policyname, p.cmd, p.roles,
    p.qual, p.with_check
  FROM pg_class c LEFT JOIN pg_policies p ON p.schemaname = 'app' AND p.tablename = c.relname
  WHERE c.relnamespace = 'app'::regnamespace AND c.relkind IN ('r', 'p')
  ORDER BY c.relname, p.policyname"
superuser --dbname "$scratch" --command "$rls" >"$work/rls"
# Without the random key of pg_dump's \restrict
content() { docker exec "$target" pg_dump --username postgres "$1" | sed '/^\\\(un\)\{0,1\}restrict /d' | md5sum; }

check_copy() { # <label> <role> <database>
  echo "# the copy of role $2"
  if [ "$(cat "$work/$1.status")" = 0 ]; then pass "copy-import succeeds"
  else fail "copy-import failed"; cat "$work/$1.out"; return; fi
  equal "the three tables are empty, with rows in the source" \
    "$(in_target postgres "$3" --command "SELECT (SELECT count(*) FROM app.sessions)
      + (SELECT count(*) FROM app.login_attempts) + (SELECT count(*) FROM app.login_ip_attempts)"
    )/$(superuser --dbname "$scratch" --command "SELECT (SELECT count(*) FROM app.sessions)
      + (SELECT count(*) FROM app.login_attempts) + (SELECT count(*) FROM app.login_ip_attempts)")" 0/6
  in_target postgres "$3" --command "$rls" >"$work/rls-$1"
  cmp -s "$work/rls" "$work/rls-$1" && grep -q '^entries|t|t|tenant_isolation|' "$work/rls-$1" \
    && pass "RLS and its policies are those of the source" \
    || { fail "RLS differs from the source"; diff "$work/rls" "$work/rls-$1" || true; }
  equal "every object belongs to $2" "$(in_target postgres "$3" --command "
    SELECT count(*) FROM (
      SELECT relowner AS o FROM pg_class WHERE relnamespace = 'app'::regnamespace
      UNION ALL SELECT proowner FROM pg_proc WHERE pronamespace = 'app'::regnamespace
      UNION ALL SELECT nspowner FROM pg_namespace WHERE nspname = 'app') x
    WHERE o <> '$2'::regrole")" 0
  content "$3" >"$work/before"
  if import "$target" "$2" "$3" "$file" >"$work/again-$1" 2>&1; then
    fail "a second import was accepted"
  else
    grep -q "already has schema app" "$work/again-$1" && pass "a second import is refused" \
      || { fail "a second import failed for another reason"; cat "$work/again-$1"; }
  fi
  content "$3" >"$work/after"
  cmp -s "$work/before" "$work/after" && pass "the refused import changed nothing" \
    || fail "the refused import changed the database"
}
check_copy super postgres copy_super
grep -qx "users 2 ok" "$work/super.out" && grep -qx "entries 2 ok" "$work/super.out" \
  && grep -qx "sessions 0 ok" "$work/super.out" \
  && pass "the manifests agree" || { fail "the rows are not checked"; cat "$work/super.out"; }

# A superuser's functions run without RLS (the spec's decision log): the output must say so
equal "entries_list of a superuser's copy ignores app.user_id" "$(in_target postgres copy_super <<'SQL'
SELECT id AS a FROM app.users WHERE email = 'a@copy-test.example' \gset
SET app.user_id = :'a';
SELECT count(*) FROM app.entries_list(NULL, NULL, NULL, NULL, NULL);
SQL
)" 2
grep -q "do NOT run the app on this copy" "$work/super.out" \
  && pass "the import warns about it" || { fail "no warning"; cat "$work/super.out"; }

check_copy plain plain copy_plain
grep -q "do NOT run the app" "$work/plain.out" && fail "a plain owner got the warning" \
  || pass "a plain owner gets no such warning"
grep -q "the rows are not checked" "$work/plain.out" \
  && grep -qx "entries 2 exported, not checked" "$work/plain.out" \
  && pass "the check is skipped, and says so" || { fail "no message about the check"; cat "$work/plain.out"; }
# As the owner, in one session: nobody's rows, then those of user a
in_target plain copy_plain >"$work/rows" <<'SQL'
SELECT 'none ' || count(*) FROM app.entries;
SELECT id AS a FROM app.users WHERE email = 'a@copy-test.example' \gset
SET app.user_id = :'a';
SELECT 'table ' || string_agg(title, ',') FROM app.entries;
SELECT 'function ' || string_agg(title, ',') FROM app.entries_list(NULL, NULL, NULL, NULL, NULL);
SQL
equal "the owner sees one user's rows, and entries_list works" "$(paste -sd ';' "$work/rows")" \
  "none 0;table copyprobe a;function copyprobe a"

echo "# the output"
status=0
grep -lwF -e "$target_password" -e "$backup_password" -e "$owner_password" -e copyprobe \
  -e a@copy-test.example -e b@copy-test.example -e z@copy-test.example \
  "$work"/export "$work"/export-* "$work"/*.out "$work"/again-* >"$work/leaks" || status=$?
# 1 is no match; 2 is an error of grep, which proves nothing
equal "no secret and no row in any output" "$status $(xargs -r -n 1 basename <"$work/leaks")" "1 "

echo
if [ "$failures" -eq 0 ]; then
  echo "copy-test: all passed"
else
  echo "copy-test: $failures failed"
  exit 1
fi
