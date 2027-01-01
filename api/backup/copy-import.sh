#!/usr/bin/env bash
# Loads a file of copy-export.sh into an empty database of any PostgreSQL 17 (spec 12).
#
#   copy-import.sh -        (the file on stdin, from just copy-import)
#
# Environment: PGHOST, PGDATABASE, PGUSER, PGPASSWORD, and PGPORT and PGSSLMODE if needed. PGUSER
# must own the database; every object will belong to it. Refuses a database that has schema app.
# Everything is loaded in one transaction. Nothing here prints a row.
set -euo pipefail
umask 077

: "${PGHOST:?must be set}" "${PGDATABASE:?must be set}"
: "${PGUSER:?must be set}" "${PGPASSWORD:?must be set}"
export PGAPPNAME=journey-copy PGCONNECT_TIMEOUT=30

here=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fail() { echo "copy-import: $*" >&2; exit 1; }
q() { psql --no-psqlrc --quiet --no-align --tuples-only --set ON_ERROR_STOP=1 "$@"; }

# 1. Refusals, before anything is written. Only the two files are taken out of the archive
cat >"$work/copy.tar.gz"
tar --extract --gzip --file "$work/copy.tar.gz" --directory "$work" dump.sql manifest.jsonl \
  2>/dev/null && [ -s "$work/dump.sql" ] && [ -s "$work/manifest.jsonl" ] \
  || fail "the file is damaged, or lacks dump.sql or manifest.jsonl"
version=$(q --command "SELECT current_setting('server_version_num')::int / 10000") \
  || fail "cannot connect to the database"
[ "$version" = 17 ] || fail "the server is PostgreSQL $version; the copy needs 17"
existing=$(q --command "SELECT to_regnamespace('app') IS NOT NULL")
[ "$existing" = f ] || fail "the database already has schema app; import only into an empty one"

# 2. Extension and dump in one transaction. unaccent is trusted: a database's owner can create it.
# Errors as codes only: a message can quote a row, in the words and quotes of the server's language
q --set VERBOSITY=sqlstate --single-transaction \
  --command 'CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public' \
  --file "$work/dump.sql" >/dev/null 2>"$work/load.log" \
  || {
    sed -n 's/^psql:[^:]*:\([0-9]*\): [^:]*: *\([0-9A-Z]\{5\}\)$/dump.sql, line \1: SQLSTATE \2/p
      s/^[^:]*: *\([0-9A-Z]\{5\}\)$/SQLSTATE \1/p' "$work/load.log" | tail -n 1 >&2
    fail "the copy does not load; the database is unchanged"
  }

# 3. The rows against the manifest, if this role can read them: RLS is forced on their owner too
reads_all=$(q --command "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
if [ "$reads_all" = t ]; then
  {
    echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;"
    cat "$here/manifest.sql"
    echo "COMMIT;"
  } | q >"$work/loaded.jsonl"
  if ! cmp --silent "$work/manifest.jsonl" "$work/loaded.jsonl"; then
    differ=$({ diff "$work/manifest.jsonl" "$work/loaded.jsonl" || true; } \
      | sed -n 's/^[<>] .*"\(table\|check\)": "\([^"]*\)".*/\2/p' | sort -u | paste -sd ' ')
    fail "loaded, but the data differs from the manifest: ${differ:-the revision or the list of tables}"
  fi
  state=ok
else
  echo "copy-import: loaded, but the rows are not checked: only a superuser or a role with" \
    "BYPASSRLS can read them all, and $PGUSER is neither" >&2
  state="exported, not checked"
fi

sed -n "s/.*\"rows\": \([0-9]*\).*\"table\": \"\([^\"]*\)\".*/\2 \1 $state/p" "$work/manifest.jsonl"
echo "copy-import: done"
if [ "$reads_all" = t ]; then
  cat <<TEXT
$PGUSER bypasses row level security, so it sees every user's rows. So do the app's functions, which
now run as $PGUSER, whoever calls them and whatever app.user_id says: do NOT run the app on this copy.
For that, import into a database owned by a role that is no superuser and has no BYPASSRLS.
TEXT
else
  cat <<'TEXT'
Row level security is forced, so a query shows no rows of the journal until you choose a user, in
the same session:
  SELECT id, email FROM app.users;
  SET app.user_id = '<user id>';
TEXT
fi
