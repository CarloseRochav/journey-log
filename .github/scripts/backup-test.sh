#!/usr/bin/env bash
# Tests just backup, just restore-test and just release-migrate end to end (spec 06, slice 01).
# Runs on the host, locally or in CI, against a scratch database journey_backup_test of the
# Compose db, never the journal: two users, an extension, the revision before head.
#
#   bash .github/scripts/backup-test.sh
set -euo pipefail

cd "$(dirname "$0")/../.."
export DEV_UID=${DEV_UID:-$(id -u)}

scratch=journey_backup_test
owner_password=${JOURNEY_OWNER_PASSWORD:-dev}
head_rev=$(ls api/migrations/versions | sed -n 's/^\([0-9]\{4\}\)_.*\.py$/\1/p' | sort | tail -n 1)
prev_rev=$(ls api/migrations/versions | sed -n 's/^\([0-9]\{4\}\)_.*\.py$/\1/p' | sort | tail -n 2 | head -n 1)

# Everything the recipes read, pointed at the scratch database; nothing is uploaded
export JOURNEY_BACKUP_DATABASE_URL="postgresql://journey_backup@db:5432/$scratch"
export JOURNEY_MIGRATION_DATABASE_URL="postgresql://journey_owner:$owner_password@db:5432/$scratch"
JOURNEY_BACKUP_PASSPHRASE=$(head -c 24 /dev/urandom | base64)
export JOURNEY_BACKUP_PASSPHRASE
unset JOURNEY_BACKUP_BLOB_URL JOURNEY_BACKUP_DB_PASSWORD

work=$(mktemp -d)
made=()
failures=0
superuser() { docker compose exec -T db psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 \
  --username postgres "$@"; }
cleanup() {
  status=$?
  for file in "${made[@]}"; do rm -f "$file"; done
  [ -n "${target:-}" ] && docker rm --force "$target" >/dev/null 2>&1
  rm -rf "$work"
  superuser --dbname postgres --command "DROP DATABASE IF EXISTS $scratch WITH (FORCE)" \
    >/dev/null 2>&1 || true
  exit "$status"
}
trap cleanup EXIT

pass() { echo "ok   - $*"; }
fail() { echo "FAIL - $*"; failures=$((failures + 1)); }
revision() {
  superuser --dbname "$scratch" --no-align --tuples-only \
    --command "SELECT version_num FROM public.alembic_version"
}
# The newest archive under backups/<prefix>/, and how many there are
newest() { { ls -t backups/"$1"/*.gpg 2>/dev/null || true; } | head -n 1; }
count() { { find backups/"$1" -name '*.gpg' 2>/dev/null || true; } | wc -l; }

echo "# setup: $scratch at $prev_rev, two users, an extension"
docker compose up --build --wait --quiet-pull db >/dev/null
docker compose exec -T --env PGOPTIONS="-c client_min_messages=warning" db \
  bash /docker-entrypoint-initdb.d/00_roles.sh
superuser --dbname postgres <<SQL >/dev/null
SET client_min_messages = warning;
DROP DATABASE IF EXISTS $scratch WITH (FORCE);
CREATE DATABASE $scratch OWNER journey_owner;
REVOKE ALL ON DATABASE $scratch FROM PUBLIC;
GRANT CONNECT ON DATABASE $scratch TO journey_api, journey_backup;
SQL
# As the bootstrap does in its databases (spec 07), before any migration: from 0014 on they need
# it. Its COMMENT ON EXTENSION would need its owner; the dump must leave it out
superuser --dbname "$scratch" \
  --command 'CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public' >/dev/null
docker compose run --build --quiet-build --rm --no-deps -T migrate \
  alembic upgrade "$prev_rev" >/dev/null 2>&1

# The nightly workflow runs db-checks first, on a checkout without backups/: if Docker made the
# bind mount, it would be root's and the backup after it could not write there
echo "# db-checks, the nightly workflow's first step"
fresh=true; [ -e backups ] && fresh=false
if just db-checks >"$work/out" 2>&1; then
  pass "db-checks passes"
else
  fail "db-checks failed"; cat "$work/out"
fi
# Proves something only where backups/ did not exist yet, as in CI; never removed here, as a
# developer's backups/ may hold dumps
if ! $fresh; then
  pass "backups/ existed before; its owner is checked on a fresh checkout (CI)"
elif [ -O backups ]; then
  pass "db-checks made backups/ as this user"
else
  fail "backups/ is not this user's after db-checks"
fi

superuser --dbname "$scratch" <<'SQL' >/dev/null
SET ROLE journey_owner;
SELECT app.user_create('{"email": "a@backup-test.example", "password_hash": "x", "timezone": "Etc/UTC"}');
SELECT app.user_create('{"email": "b@backup-test.example", "password_hash": "x", "timezone": "Europe/Madrid"}');
SQL

echo "# a password in the URL is refused, by both scripts that take it"
for url in "postgresql://journey_backup:secret@db:5432/$scratch" \
  "postgresql://journey_backup:se/cret@db:5432/$scratch" \
  "postgresql://journey_backup@db:5432/$scratch?sslmode=disable&password=secret"; do
  for recipe in backup db-checks; do
    if JOURNEY_BACKUP_DATABASE_URL=$url just "$recipe" >"$work/out" 2>&1; then
      fail "$recipe accepted a password in the URL"
    elif grep -q "must not hold the password" "$work/out"; then
      pass "$recipe refuses it"
    else
      fail "$recipe failed for another reason"; cat "$work/out"
    fi
  done
done

echo "# a backup killed while it writes leaves no file"
# A gpg that writes half an archive, then stops the script with a signal, as docker stop does
mkdir "$work/bin"
cat >"$work/bin/gpg" <<'SH'
#!/bin/bash
while [ $# -gt 0 ]; do [ "$1" = --output ] && echo half >"$2" && echo "wrote half" >&2; shift; done
kill -TERM "$PPID"
SH
chmod 755 "$work" "$work/bin" "$work/bin/gpg"
# Every file, a hidden one too
files() { find backups -type f | wc -l; }
before=$(files)
status=0
docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" --volume "$work/bin:/fake:ro" \
  backup bash -c 'PATH=/fake:$PATH exec bash /opt/backup/backup.sh nightly' >"$work/out" 2>&1 \
  || status=$?
if [ "$status" = 0 ] || ! grep -q "wrote half" "$work/out"; then
  fail "the backup was not killed while it wrote"; cat "$work/out"
elif [ "$(files)" = "$before" ]; then
  pass "a killed backup leaves no file"
else
  fail "a killed backup left a file"
fi

echo "# release-migrate stops when the backup fails"
before=$(count pre-migration)
if JOURNEY_BACKUP_DB_PASSWORD=wrong just release-migrate >"$work/out" 2>&1; then
  fail "release-migrate succeeded with a failing backup"
else
  pass "release-migrate exits non-zero when the backup fails"
fi
[ "$(revision)" = "$prev_rev" ] && pass "Alembic was not invoked (still $prev_rev)" \
  || fail "the revision changed to $(revision) after a failed backup"
[ "$(count pre-migration)" = "$before" ] \
  && pass "a failed backup leaves no archive" || fail "a failed backup left an archive"

echo "# release-migrate backs up, then migrates"
if just release-migrate >"$work/out" 2>&1; then
  pass "release-migrate succeeds"
else
  fail "release-migrate failed"; sed -n '1,20p' "$work/out"
fi
pre=$(newest pre-migration); made+=("$pre")
[[ "$pre" == *"-from-$prev_rev.tar.gz.gpg" ]] && pass "the archive is named from $prev_rev" \
  || fail "unexpected archive name: $pre"
[ "$(revision)" = "$head_rev" ] && pass "the database is at $head_rev" \
  || fail "the database is at $(revision), not $head_rev"
if just restore-test "$pre" >"$work/out" 2>&1 && grep -qx "revision $prev_rev" "$work/out"; then
  pass "the pre-migration archive restores, at $prev_rev: the dump came first"
else
  fail "the pre-migration archive does not restore at $prev_rev"; cat "$work/out"
fi

# Notes exist from head on (spec 07, slice 03): per user a topic, an archived subtopic with a
# note, a live note and a trashed one. Neutral text; each body has its user's own word
echo "# notes of both users, trashed and archived included"
superuser --dbname "$scratch" <<'SQL' >/dev/null
DO $$
DECLARE
  u record;
  topic uuid;
  sub uuid;
  trashed uuid;
BEGIN
  FOR u IN SELECT id, split_part(email, '@', 1) AS who FROM app.users ORDER BY email LOOP
    PERFORM set_config('app.user_id', u.id::text, true);
    SELECT t.id INTO topic FROM app.study_topic_create('{"title": "Networking"}') t;
    SELECT t.id INTO sub FROM app.study_topic_create(
      jsonb_build_object('title', 'Transport layer', 'parent_id', topic)) t;
    PERFORM app.study_note_save(jsonb_build_object('topic_id', topic,
      'title', 'TCP handshake', 'body', 'SYN, SYN-ACK, ACK. handshakeprobe' || u.who));
    PERFORM app.study_note_save(jsonb_build_object('topic_id', sub,
      'body', 'Ports and sockets, in an archived topic'));
    SELECT n.id INTO trashed FROM app.study_note_save(jsonb_build_object('topic_id', topic,
      'body', 'A trashed note about routing')) n;
    PERFORM app.study_note_trash(trashed);
    PERFORM app.study_topic_archive(sub);
  END LOOP;
END
$$;
SQL

echo "# backup, then restore-test"
just backup >"$work/out" 2>&1 || { fail "just backup failed"; cat "$work/out"; }
nightly=$(newest nightly); made+=("$nightly")
if just restore-test "$nightly" >"$work/out" 2>&1; then
  pass "restore-test passes"
else
  fail "restore-test fails on a good archive"; cat "$work/out"
fi
grep -qx "users 2 ok" "$work/out" && pass "both users are restored" \
  || fail "the restore does not show 2 users"
grep -Eqx "metric_definitions [1-9][0-9]* ok" "$work/out" \
  && pass "a tenant table has its rows" || fail "metric_definitions has no rows after the restore"
grep -qx "study_topics 4 ok" "$work/out" && grep -qx "study_notes 6 ok" "$work/out" \
  && pass "both users' topics and notes are restored, trashed and archived included" \
  || fail "the restore does not show 4 topics and 6 notes"
grep -qx "study_note_bodies 6 ok" "$work/out" \
  && pass "the md5 over every note body matches" || fail "no note-body check after the restore"
grep -qx "study search ok" "$work/out" \
  && pass "a search finds a restored note" || fail "no search check after the restore"
grep -qx "study RLS ok" "$work/out" \
  && pass "RLS is enabled and forced on the notes tables" || fail "no RLS check after the restore"

# An archive made before the note-body checksum: the same dump without that manifest line
docker run --rm --interactive --network none --env JOURNEY_BACKUP_PASSPHRASE \
  journey-log-backup bash -c '
    set -euo pipefail; cd "$(mktemp -d)"
    export GNUPGHOME="$PWD/gnupg"; mkdir -m 700 "$GNUPGHOME"
    gpg --batch --quiet --decrypt --passphrase-fd 5 --pinentry-mode loopback 5<<<"$JOURNEY_BACKUP_PASSPHRASE" | tar -xz
    grep -q "study_note_bodies" manifest.jsonl
    sed -i "/study_note_bodies/d" manifest.jsonl
    tar -cz dump.sql manifest.jsonl | gpg --batch --quiet --symmetric --cipher-algo AES256 \
      --passphrase-fd 5 --pinentry-mode loopback 5<<<"$JOURNEY_BACKUP_PASSPHRASE"
  ' <"$nightly" >"$work/older.gpg"
if just restore-test "$work/older.gpg" >"$work/out" 2>&1 \
  && grep -qx "study_note_bodies: not in this archive (made before it existed)" "$work/out"; then
  pass "an archive without the note-body checksum still restores"
else
  fail "an archive without the note-body checksum does not restore"; cat "$work/out"
fi

echo "# restore-test refuses damaged archives"
size=$(stat -c %s "$nightly")
cp "$nightly" "$work/flipped.gpg"
offset=$((size / 2))
byte=$(od -An -tu1 -j "$offset" -N1 "$work/flipped.gpg" | tr -d ' ')
printf "$(printf '\\%03o' $(((byte + 1) % 256)))" \
  | dd of="$work/flipped.gpg" bs=1 seek="$offset" conv=notrunc status=none
just restore-test "$work/flipped.gpg" >"$work/out" 2>&1 \
  && fail "a flipped byte passed" || pass "a flipped byte fails"
head -c $((size / 2)) "$nightly" >"$work/truncated.gpg"
just restore-test "$work/truncated.gpg" >"$work/out" 2>&1 \
  && fail "a truncated file passed" || pass "a truncated file fails"

# One row changed and encrypted again with the right passphrase: only the manifest can tell
docker run --rm --interactive --network none --env JOURNEY_BACKUP_PASSPHRASE \
  journey-log-backup bash -c '
    set -euo pipefail; cd "$(mktemp -d)"
    export GNUPGHOME="$PWD/gnupg"; mkdir -m 700 "$GNUPGHOME"
    gpg --batch --quiet --decrypt --passphrase-fd 5 --pinentry-mode loopback 5<<<"$JOURNEY_BACKUP_PASSPHRASE" | tar -xz
    grep -q "a@backup-test.example" dump.sql
    sed -i "s/a@backup-test.example/z@backup-test.example/" dump.sql
    tar -cz dump.sql manifest.jsonl | gpg --batch --quiet --symmetric --cipher-algo AES256 \
      --passphrase-fd 5 --pinentry-mode loopback 5<<<"$JOURNEY_BACKUP_PASSPHRASE"
  ' <"$nightly" >"$work/edited.gpg"
if just restore-test "$work/edited.gpg" >"$work/out" 2>&1; then
  fail "a changed row passed"
else
  grep -q "differs from the manifest: users" "$work/out" \
    && pass "a changed row fails on the manifest, naming users" \
    || { fail "a changed row failed for another reason"; cat "$work/out"; }
fi

# One note body changed after the dump: the manifest must name it
docker run --rm --interactive --network none --env JOURNEY_BACKUP_PASSPHRASE \
  journey-log-backup bash -c '
    set -euo pipefail; cd "$(mktemp -d)"
    export GNUPGHOME="$PWD/gnupg"; mkdir -m 700 "$GNUPGHOME"
    gpg --batch --quiet --decrypt --passphrase-fd 5 --pinentry-mode loopback 5<<<"$JOURNEY_BACKUP_PASSPHRASE" | tar -xz
    grep -q "handshakeprobea" dump.sql
    sed -i "s/handshakeprobea/handshakeprobez/" dump.sql
    tar -cz dump.sql manifest.jsonl | gpg --batch --quiet --symmetric --cipher-algo AES256 \
      --passphrase-fd 5 --pinentry-mode loopback 5<<<"$JOURNEY_BACKUP_PASSPHRASE"
  ' <"$nightly" >"$work/body.gpg"
if just restore-test "$work/body.gpg" >"$work/out" 2>&1; then
  fail "a changed note body passed"
else
  grep -q "differs from the manifest: .*study_note_bodies" "$work/out" \
    && grep -q "differs from the manifest: .*study_notes" "$work/out" \
    && pass "a changed note body fails on the manifest, naming study_notes and study_note_bodies" \
    || { fail "a changed note body failed for another reason"; cat "$work/out"; }
fi

echo "# just restore: into an empty server, never over data"
target=journey-restore-target-$$
docker run --detach --quiet --name "$target" \
  --env POSTGRES_PASSWORD=admin --env JOURNEY_DATABASES=journey \
  --env JOURNEY_OWNER_PASSWORD=owner --env JOURNEY_API_PASSWORD=api \
  --env JOURNEY_BACKUP_PASSWORD=backup --env JOURNEY_RESTORE_PASSWORD=restore \
  --volume "$PWD/api/bootstrap:/docker-entrypoint-initdb.d:ro" postgres:17 >/dev/null
stop_target() { docker rm --force "$target" >/dev/null 2>&1 || true; }
for _ in $(seq 60); do
  docker exec "$target" pg_isready --quiet --host 127.0.0.1 && break
  sleep 1
done
restore_into_target() {
  PGHOST=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$target") \
    PGUSER=postgres PGPASSWORD=admin PGDATABASE=postgres PGSSLMODE=disable \
    JOURNEY_RESTORE_PASSWORD=restore JOURNEY_BACKUP_PASSWORD=backup \
    just restore "$nightly"
}
if restore_into_target >"$work/out" 2>&1 && grep -qx "users 2 ok" "$work/out"; then
  pass "just restore fills an empty server and checks it"
else
  fail "just restore failed on an empty server"; cat "$work/out"
fi
gone=$(docker exec "$target" psql --username postgres --no-align --tuples-only \
  --command "SELECT count(*) FROM pg_roles WHERE rolname = 'journey_restore'")
[ "$gone" = 0 ] && pass "journey_restore is dropped after the restore" \
  || fail "journey_restore still exists"
# A second attempt starts, like the first, with the bootstrap making journey_restore
docker exec "$target" bash /docker-entrypoint-initdb.d/00_roles.sh >/dev/null 2>&1
if restore_into_target >"$work/out" 2>&1; then
  fail "just restore restored over data"
else
  grep -q "already has schema app" "$work/out" && pass "just restore refuses a database with data" \
    || { fail "just restore failed for another reason"; cat "$work/out"; }
fi
stop_target

echo
if [ "$failures" -eq 0 ]; then
  echo "backup-test: all passed"
else
  echo "backup-test: $failures failed"
  exit 1
fi
