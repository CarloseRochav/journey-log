#!/usr/bin/env bash
# Runs checks.sql against JOURNEY_BACKUP_DATABASE_URL (spec 06): every night against production,
# before its dump. Prints the violations and fails if there are any; prints no row.
set -euo pipefail

url=${JOURNEY_BACKUP_DATABASE_URL:?must be set}
: "${PGPASSWORD:?must be set}"
if [[ "$url" =~ ^[a-z]+://[^/@]*:.*@ || "$url" =~ [?\&]password= ]]; then
  echo "checks: JOURNEY_BACKUP_DATABASE_URL must not hold the password; set PGPASSWORD" >&2
  exit 2
fi

violations=$(psql "$url" --no-psqlrc --quiet --no-align --tuples-only --set ON_ERROR_STOP=1 \
  --field-separator ': ' --file "$(dirname "$(realpath "$0")")/checks.sql")
if [ -n "$violations" ]; then
  echo "$violations" >&2
  echo "checks: $(wc -l <<<"$violations") violations" >&2
  exit 1
fi
echo "checks: no violations"
