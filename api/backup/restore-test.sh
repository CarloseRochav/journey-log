#!/usr/bin/env bash
# Proves an archive of backup.sh restores (spec 06). Runs in a throwaway container of this
# image, as postgres, without network: its own server, the same bootstrap as every database,
# the restore as journey_restore (the path of a recovery on Neon, which has no superuser),
# then the manifest and checks.sql.
#
#   restore-test.sh <archive>     or, with the archive on stdin:  restore-test.sh -
#
# Environment: JOURNEY_BACKUP_PASSPHRASE. Prints one line per table and per check, and never a row.
set -euo pipefail

archive=${1:?usage: restore-test.sh <archive | ->}
: "${JOURNEY_BACKUP_PASSPHRASE:?must be set}"
here=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
# gpg keeps its state here; nothing outlives the run
export GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME"
data="$work/data"
socket="$work/socket"

cleanup() {
  status=$?
  pg_ctl --pgdata "$data" --mode immediate stop >/dev/null 2>&1 || true
  rm -rf "$work"
  [ "$status" -eq 0 ] || echo "restore-test: FAILED" >&2
  exit "$status"
}
trap cleanup EXIT

fail() { echo "restore-test: $*" >&2; exit 1; }

# The archive comes on stdin from just restore-test, so its file mode never matters
if [ "$archive" = - ]; then
  cat >"$work/in.gpg"
  archive="$work/in.gpg"
fi

# 1. Decrypt and unpack. gpg's integrity check refuses a changed byte or a truncated file
mkdir "$work/archive"
gpg --batch --quiet --no-tty --decrypt --passphrase-fd 5 --pinentry-mode loopback \
  --output "$work/archive.tar.gz" "$archive" 5<<<"$JOURNEY_BACKUP_PASSPHRASE" \
  || fail "the archive does not decrypt (wrong passphrase, or damaged)"
tar --extract --gzip --file "$work/archive.tar.gz" --directory "$work/archive" \
  || fail "the archive does not unpack"
[ -s "$work/archive/dump.sql" ] && [ -s "$work/archive/manifest.jsonl" ] \
  || fail "the archive lacks dump.sql or manifest.jsonl"

# 2. A server of its own, reachable only through a socket in the work folder
mkdir "$socket"
initdb --pgdata "$data" --username postgres --auth trust --encoding UTF8 --locale C.UTF-8 \
  >/dev/null
pg_ctl --pgdata "$data" --silent --wait \
  --options "-c listen_addresses='' -c unix_socket_directories='$socket' -c fsync=off" \
  --log "$work/server.log" start
export PGHOST="$socket" PGUSER=postgres

random() { head -c 24 /dev/urandom | base64 | tr -d '/+='; }
JOURNEY_OWNER_PASSWORD=$(random) JOURNEY_API_PASSWORD=$(random) \
  JOURNEY_BACKUP_PASSWORD=$(random) JOURNEY_RESTORE_PASSWORD=$(random) \
  JOURNEY_DATABASES=journey bash "$here/00_roles.sh" >/dev/null

q() { psql --no-psqlrc --quiet --no-align --tuples-only --set ON_ERROR_STOP=1 "$@"; }

# 3. Restore as journey_restore, then end the way a recovery ends
q --username journey_restore --dbname journey --single-transaction \
  --file "$work/archive/dump.sql" >/dev/null 2>"$work/restore.log" \
  || {
    # The line and the message up to its first quote: a quoted value can be a row's text
    sed -n '/ERROR/{s/^psql:[^:]*:\([0-9]*\): ERROR: *\([^"]*\).*/line \1: \2/p;q}' \
      "$work/restore.log" | cut -c1-200 >&2
    fail "the dump does not restore"
  }
# A grant to journey_restore that REASSIGN does not move makes the DROP fail, as on Neon
# As journey_restore itself, as on Neon, where the admin role need not hold the owner's privileges
q --username journey_restore --dbname journey \
  --command "REASSIGN OWNED BY journey_restore TO journey_owner" >/dev/null
q --dbname postgres --command "DROP ROLE journey_restore" >/dev/null \
  || fail "journey_restore cannot be dropped after the restore"

# 4. The manifest of the restored database, read as the role that wrote the original
{
  echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;"
  cat "$here/manifest.sql"
  echo "COMMIT;"
} | q --username journey_backup --dbname journey >"$work/restored.jsonl"

# An archive made before the note-body checksum existed (spec 07) has no such line: compare
# without it rather than refuse every older dump
if [ -n "$(sed -n '/"check": "study_note_bodies"/p' "$work/restored.jsonl")" ] \
  && [ -z "$(sed -n '/"check": "study_note_bodies"/p' "$work/archive/manifest.jsonl")" ]; then
  sed -i '/"check": "study_note_bodies"/d' "$work/restored.jsonl"
  echo "study_note_bodies: not in this archive (made before it existed)"
fi

table_of() { sed -n 's/.*"\(table\|check\)": "\([^"]*\)".*/\2/p'; }
if ! cmp --silent "$work/archive/manifest.jsonl" "$work/restored.jsonl"; then
  differ=$({ diff "$work/archive/manifest.jsonl" "$work/restored.jsonl" || true; } \
    | sed -n 's/^[<>] //p' | table_of | sort -u | paste -sd ' ')
  fail "the restored data differs from the manifest: ${differ:-the revision or the list of tables}"
fi

# 5. Every rule of the database, the role rules included
violations=$(q --dbname journey --field-separator ': ' --file "$here/checks.sql")
[ -z "$violations" ] || { echo "$violations" >&2; fail "checks.sql found violations"; }

# 6. Notes (spec 07): RLS still enabled and forced on both tables (checks.sql also checks the
# policy), and the search column, which a dump leaves out and the restore computes again, finds
# a restored note through its GIN index.
# The word searched for is never printed
study=$(q --dbname journey --command "SELECT to_regclass('app.study_notes') IS NOT NULL")
if [ "$study" = t ]; then
  open=$(q --dbname journey --command "
    SELECT string_agg(c.relname, ' ' ORDER BY c.relname) FROM pg_class c
    WHERE c.oid IN ('app.study_topics'::regclass, 'app.study_notes'::regclass)
      AND NOT (c.relrowsecurity AND c.relforcerowsecurity)")
  [ -z "$open" ] || fail "row level security is not enabled and forced on: $open"
  # Without the index the planner would fall back to a sequential scan and still find the note
  index=$(q --dbname journey --command "
    SELECT coalesce(bool_and(i.indisvalid AND i.indisready), false) FROM pg_index i
    WHERE i.indexrelid = to_regclass('app.study_notes_search_idx')")
  [ "$index" = t ] || fail "the search index of study_notes is missing or not valid"
  found=$(q --dbname journey <<'SQL'
-- Only a bitmap scan is left, and only the GIN index on search can give it a condition
SET enable_seqscan = off;
SET enable_indexscan = off;
-- The word comes from the text search parser, as the search column does: a URL, a host or a
-- number is one token there, so a regex could pick a word the column never holds. The first
-- live note, by id, with a word of at least 3 characters
WITH known AS MATERIALIZED (
  SELECT n.id, w.token AS word
  FROM app.study_notes n
  CROSS JOIN LATERAL (
    SELECT d.token FROM ts_debug('simple', app.study_unaccent(n.body)) d
    WHERE d.alias IN ('asciiword', 'word', 'numword') AND length(d.token) >= 3
      -- A longer token is left out of a tsvector, and of the query
      AND octet_length(d.token) < 2047
    ORDER BY length(d.token) DESC, d.token COLLATE "C" LIMIT 1
  ) w
  WHERE n.deleted_at IS NULL
  ORDER BY n.id LIMIT 1
),
hits AS MATERIALIZED (
  SELECT s.id FROM app.study_notes s, known k
  WHERE s.search @@ websearch_to_tsquery('simple', app.study_unaccent(k.word))
)
SELECT CASE
  WHEN NOT EXISTS (SELECT 1 FROM known) THEN 'none'
  WHEN (SELECT id FROM known) IN (SELECT id FROM hits) THEN 'found'
  ELSE 'missing'
END;
SQL
  )
  case "$found" in
    found) echo "study search ok" ;;
    none) echo "study search: no live note with a word to search for" ;;
    *) fail "a restored note is not found by search" ;;
  esac
  echo "study RLS ok"
fi

# One line per table: its name, its rows, ok
sed -n 's/.*"revision": *\(.*\)}$/revision \1/p' "$work/restored.jsonl" | tr -d '"'
sed -n 's/.*"rows": \([0-9]*\).*"table": "\([^"]*\)".*/\2 \1 ok/p' "$work/restored.jsonl"
sed -n 's/.*"check": "\([^"]*\)".*"notes": \([0-9]*\).*/\1 \2 ok/p' "$work/restored.jsonl"
echo "restore-test: passed"
