#!/usr/bin/env bash
# Dumps the database into one encrypted archive (spec 06): a plain-SQL pg_dump and its manifest,
# both read from one exported snapshot, then tar | gzip | gpg (AES256).
#
#   backup.sh <nightly|pre-migration>
#
# Environment: JOURNEY_BACKUP_DATABASE_URL (as journey_backup, the direct URL, no password in
# it), PGPASSWORD, JOURNEY_BACKUP_PASSPHRASE. Writes /backups/<prefix>/<name> and prints
# "<prefix>/<name>" as the last line of stdout; everything else goes to stderr.
# No secret is ever an argument, and nothing here prints a row.
set -euo pipefail

prefix=${1:-nightly}
case "$prefix" in
  nightly | pre-migration) ;;
  *) echo "backup: the prefix is nightly or pre-migration, not '$prefix'" >&2; exit 2 ;;
esac

url=${JOURNEY_BACKUP_DATABASE_URL:?must be set}
: "${PGPASSWORD:?must be set}"
: "${JOURNEY_BACKUP_PASSPHRASE:?must be set}"
# A password in the URL would be an argument of psql and pg_dump, visible in the process list
if [[ "$url" =~ ^[a-z]+://[^/@]*:.*@ || "$url" =~ [?\&]password= ]]; then
  echo "backup: JOURNEY_BACKUP_DATABASE_URL must not hold the password; set PGPASSWORD" >&2
  exit 2
fi
export PGAPPNAME=journey-backup PGCONNECT_TIMEOUT=30

here=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
# gpg keeps its state here; nothing outlives the run
export GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME"
partial=""
snapshot_pid=""
cleanup() {
  status=$?
  [ -n "$snapshot_pid" ] && kill "$snapshot_pid" 2>/dev/null || true
  rm -rf "$work"
  # Never leave a partial archive behind, whatever the status: killed by a signal, bash can report
  # 0 here. A finished archive was renamed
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
  echo "backup: could not export a snapshot (the pooled URL cannot; use the direct one)" >&2
  exit 1
fi

# 2. The manifest, in that snapshot
{
  echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;"
  echo "SET TRANSACTION SNAPSHOT '$snapshot';"
  cat "$here/manifest.sql"
  echo "COMMIT;"
} | psql_q >"$work/manifest.jsonl"
revision=$(sed -n '1s/.*"revision": *"\{0,1\}\([^",}]*\)"\{0,1\}.*/\1/p' "$work/manifest.jsonl")
[ "$revision" = null ] && revision=none

# 3. The dump, in the same snapshot. Owners and grants are kept, so a restore has the same
# privileges; extensions are the bootstrap's, so it creates them before a restore
pg_dump "$url" --format=plain --quote-all-identifiers --snapshot="$snapshot" \
  --exclude-extension='*' --file="$work/dump.sql"

echo "COMMIT;" >&3
exec 3>&- 4<&-
wait "$snapshot_pid"
snapshot_pid=""

# 4. Archive and encrypt; the passphrase goes in on a file descriptor
stamp=$(date -u +%Y%m%dT%H%M%SZ)
name="journey-$stamp.tar.gz.gpg"
[ "$prefix" = pre-migration ] && name="journey-$stamp-from-$revision.tar.gz.gpg"
mkdir -p "/backups/$prefix"
out="/backups/$prefix/$name"
partial="/backups/$prefix/.$name.partial"
tar --create --gzip --directory "$work" dump.sql manifest.jsonl \
  | gpg --batch --quiet --no-tty --yes --symmetric --cipher-algo AES256 \
      --passphrase-fd 5 --pinentry-mode loopback --output "$partial" \
      5<<<"$JOURNEY_BACKUP_PASSPHRASE"
mv "$partial" "$out"

echo "backup: $prefix/$name, $(stat -c %s "$out") bytes, $(($(wc -l <"$work/manifest.jsonl") - 1)) tables" >&2
echo "$prefix/$name"
