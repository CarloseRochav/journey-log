#!/usr/bin/env bash
# Writes a plain copy of the database that loads into any PostgreSQL 17 (spec 12): every user's
# rows, NOT encrypted. Not a backup: that is backup.sh, whose snapshot and manifest this follows.
#
#   copy-export.sh
#
# Environment: JOURNEY_BACKUP_DATABASE_URL (as journey_backup, the direct URL, no password in
# it), PGPASSWORD. Writes /exports/copy/<name> with mode 600 and prints "copy/<name>" as the last
# line of stdout; everything else goes to stderr. Nothing here prints a row.
set -euo pipefail
umask 077

url=${JOURNEY_BACKUP_DATABASE_URL:?must be set}
: "${PGPASSWORD:?must be set}"
# A password in the URL would be an argument of psql and pg_dump, visible in the process list
if [[ "$url" =~ ^[a-z]+://[^/@]*:.*@ || "$url" =~ [?\&]password= ]]; then
  echo "copy-export: JOURNEY_BACKUP_DATABASE_URL must not hold the password; set PGPASSWORD" >&2
  exit 2
fi
export PGAPPNAME=journey-copy PGCONNECT_TIMEOUT=30

# In the copy, but empty: a copied session would sign someone in, and login failures are no use
without_rows="sessions login_attempts login_ip_attempts"

here=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
partial=""
snapshot_pid=""
cleanup() {
  status=$?
  [ -n "$snapshot_pid" ] && kill "$snapshot_pid" 2>/dev/null || true
  rm -rf "$work"
  # Whatever the status: killed by a signal, bash can report 0 here. A finished file was renamed
  [ -n "$partial" ] && rm -f "$partial"
  exit "$status"
}
trap cleanup EXIT

psql_q() { psql "$url" --no-psqlrc --quiet --no-align --tuples-only --set ON_ERROR_STOP=1 "$@"; }

# 1. One snapshot, held open by a session in the background until the dump is done
mkfifo "$work/to_snapshot" "$work/from_snapshot"
psql_q <"$work/to_snapshot" >"$work/from_snapshot" &
snapshot_pid=$!
exec 3>"$work/to_snapshot" 4<"$work/from_snapshot"
echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SELECT pg_export_snapshot();" >&3
if ! read -r -t 60 snapshot <&4 || [ -z "$snapshot" ]; then
  echo "copy-export: could not export a snapshot (the pooled URL cannot; use the direct one)" >&2
  exit 1
fi

# 2. The manifest, in that snapshot
{
  echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;"
  echo "SET TRANSACTION SNAPSHOT '$snapshot';"
  cat "$here/manifest.sql"
  echo "COMMIT;"
} | psql_q >"$work/all.jsonl"
# The lines of the tables left empty, as manifest.sql writes them for a table without rows
cp "$work/all.jsonl" "$work/manifest.jsonl"
no_rows=$(printf '' | md5sum | cut -d ' ' -f 1)
exclude=()
for table in $without_rows; do
  sed -i "s/^{.*\"table\": \"$table\".*}\$/{\"md5\": \"$no_rows\", \"rows\": 0, \"table\": \"$table\", \"per_user\": {}}/" \
    "$work/manifest.jsonl"
  exclude+=(--exclude-table-data="app.$table")
done
revision=$(sed -n '1s/.*"revision": *"\{0,1\}\([^",}]*\)"\{0,1\}.*/\1/p' "$work/manifest.jsonl")
if [ -z "$revision" ] || [ "$revision" = null ]; then
  echo "copy-export: the database has no migration applied; there is nothing to copy" >&2
  exit 1
fi

# 3. The dump, in the same snapshot. Without owners and grants: everything becomes the importer's
pg_dump "$url" --format=plain --no-owner --no-privileges --quote-all-identifiers \
  --snapshot="$snapshot" --exclude-extension='*' "${exclude[@]}" --file="$work/body.sql"

echo "COMMIT;" >&3
exec 3>&- 4<&-
wait "$snapshot_pid"
snapshot_pid=""

# 4. The archive
{
  echo "-- A copy of journey-log for PostgreSQL 17 (just copy-import). Not encrypted"
  echo "-- Alembic revision: $revision"
  echo "-- Exported at: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  cat "$work/body.sql"
} >"$work/dump.sql"
rm "$work/body.sql"
name="journey-copy-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
mkdir -p /exports/copy
partial="/exports/copy/.$name.partial"
tar --create --gzip --directory "$work" --file "$partial" dump.sql manifest.jsonl
mv "$partial" "/exports/copy/$name"

echo "copy-export: NOT encrypted, with every user's rows: delete it when done" >&2
echo "copy/$name"
