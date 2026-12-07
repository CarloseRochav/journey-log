#!/usr/bin/env bash
# Restores an archive into a real, empty database: the recovery of docs/RECOVERY.md. The same
# path as restore-test.sh, against the server PGHOST names (a new Neon project or branch).
#
#   restore.sh -        (the archive on stdin, from just restore)
#
# Environment:
#   PGHOST, PGSSLMODE, and PGUSER/PGPASSWORD/PGDATABASE of an admin role (Neon's project owner,
#     on neondb), which drops journey_restore at the end
#   JOURNEY_RESTORE_PASSWORD   journey_restore, made by the bootstrap for this restore
#   JOURNEY_BACKUP_PASSWORD    journey_backup, to read the manifest back
#   JOURNEY_BACKUP_PASSPHRASE
# Refuses a database journey that already has schema app: it never restores over data.
set -euo pipefail

: "${PGHOST:?must be set}" "${PGUSER:?must be set}" "${PGPASSWORD:?must be set}"
: "${JOURNEY_RESTORE_PASSWORD:?must be set}" "${JOURNEY_BACKUP_PASSWORD:?must be set}"
: "${JOURNEY_BACKUP_PASSPHRASE:?must be set}"
admin_db=${PGDATABASE:-postgres}
admin_password=$PGPASSWORD
here=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
export GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME"
q() { psql --no-psqlrc --quiet --no-align --tuples-only --set ON_ERROR_STOP=1 "$@"; }
restore_role_dropped=false
cleanup() {
  status=$?
  rm -rf "$work"
  # A failed restore must not leave a BYPASSRLS login behind
  if [ "$status" -ne 0 ] && [ "$restore_role_dropped" = false ]; then
    if PGPASSWORD=$admin_password q --dbname "$admin_db" \
      --command "DROP ROLE IF EXISTS journey_restore" >/dev/null 2>&1; then
      echo "restore: dropped journey_restore after the failure" >&2
    else
      echo "restore: drop journey_restore by hand (docs/RECOVERY.md, step 3)" >&2
    fi
  fi
  exit "$status"
}
trap cleanup EXIT
fail() { echo "restore: $*" >&2; exit 1; }

cat >"$work/in.gpg"
gpg --batch --quiet --no-tty --decrypt --passphrase-fd 5 --pinentry-mode loopback \
  --output "$work/archive.tar.gz" "$work/in.gpg" 5<<<"$JOURNEY_BACKUP_PASSPHRASE" \
  || fail "the archive does not decrypt (wrong passphrase, or damaged)"
mkdir "$work/archive"
tar --extract --gzip --file "$work/archive.tar.gz" --directory "$work/archive"

existing=$(PGPASSWORD=$JOURNEY_RESTORE_PASSWORD q --username journey_restore --dbname journey \
  --command "SELECT to_regnamespace('app') IS NOT NULL")
[ "$existing" = f ] || fail "database journey already has schema app; restore only into an empty one"

echo "restore: loading as journey_restore" >&2
PGPASSWORD=$JOURNEY_RESTORE_PASSWORD q --username journey_restore --dbname journey \
  --single-transaction --file "$work/archive/dump.sql" >/dev/null 2>"$work/restore.log" \
  || {
    sed -n '/ERROR/{s/^psql:[^:]*:\([0-9]*\): ERROR: *\([^"]*\).*/line \1: \2/p;q}' \
      "$work/restore.log" | cut -c1-200 >&2
    fail "the dump does not restore; database journey is unchanged"
  }

echo "restore: handing everything to journey_owner, dropping journey_restore" >&2
# As journey_restore itself: Neon's admin role need not hold journey_owner's privileges
PGPASSWORD=$JOURNEY_RESTORE_PASSWORD q --username journey_restore --dbname journey \
  --command "REASSIGN OWNED BY journey_restore TO journey_owner" >/dev/null
PGPASSWORD=$admin_password q --dbname "$admin_db" --command "DROP ROLE journey_restore" >/dev/null \
  || fail "journey_restore cannot be dropped: something is still granted to it"
restore_role_dropped=true

{
  echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;"
  cat "$here/manifest.sql"
  echo "COMMIT;"
} | PGPASSWORD=$JOURNEY_BACKUP_PASSWORD q --username journey_backup --dbname journey \
  >"$work/restored.jsonl"
# An archive made before the note-body checksum existed (spec 07) has no such line
if [ -n "$(sed -n '/"check": "study_note_bodies"/p' "$work/restored.jsonl")" ] \
  && [ -z "$(sed -n '/"check": "study_note_bodies"/p' "$work/archive/manifest.jsonl")" ]; then
  sed -i '/"check": "study_note_bodies"/d' "$work/restored.jsonl"
  echo "restore: study_note_bodies is not in this archive (made before it existed)" >&2
fi
cmp --silent "$work/archive/manifest.jsonl" "$work/restored.jsonl" \
  || fail "the restored data differs from the archive's manifest"

violations=$(PGPASSWORD=$JOURNEY_BACKUP_PASSWORD q --username journey_backup --dbname journey --field-separator ': ' \
  --file "$here/checks.sql")
[ -z "$violations" ] || { echo "$violations" >&2; fail "checks.sql found violations"; }

sed -n 's/.*"rows": \([0-9]*\).*"table": "\([^"]*\)".*/\2 \1 ok/p' "$work/restored.jsonl"
sed -n 's/.*"check": "\([^"]*\)".*"notes": \([0-9]*\).*/\1 \2 ok/p' "$work/restored.jsonl"
echo "restore: done; point the api app at this database (docs/RECOVERY.md)"
