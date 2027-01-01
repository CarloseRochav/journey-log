# Containers that write to the repo run as the host user
export DEV_UID := `id -u`

[private]
default:
    @just --list

# Start the stack
up:
    docker compose up --build --detach

# Start nginx and the API, without Vite
up-prod:
    docker compose --profile prod up --build web-nginx

# Stop the stack, nginx included; never removes volumes
down:
    docker compose --profile prod down

# Apply migrations to the journey database (on the host)
migrate:
    docker compose run --build --rm migrate

# Create the next numbered migration
migration name:
    {{ if env("IN_DEV", "") == "1" { "just _migration" } else { "docker compose run --build --rm --no-deps -T dev just _migration" } }} {{ quote(name) }}

# Add a user: <email> [--timezone <name>]; asks for the password, or reads it from stdin
[no-exit-message]
[positional-arguments]
create-user *args:
    @just _journey create-user "$@"

# Change a user's password and end their sessions: <email>
[no-exit-message]
[positional-arguments]
set-password *args:
    @just _journey set-password "$@"

# Delete a user and all their data: <email>; asks for the email again, or reads it from stdin
[no-exit-message]
[positional-arguments]
delete-user *args:
    @just _journey delete-user "$@"

# Apply api/seeds/local/personal.toml to a user: <email>
[no-exit-message]
[positional-arguments]
seed-local email:
    @if [ ! -f api/seeds/local/personal.toml ]; then \
    echo "seed-local: no api/seeds/local/personal.toml; see api/seeds/personal.example.toml" >&2; exit 1; fi; \
    docker compose run --build --quiet-build --rm -T --user "$(id -u):$(id -g)" \
        --volume "$PWD/api/seeds/local:/seeds:ro" migrate \
        journey seed-local "$1" /seeds/personal.toml

# Write a user's study notes as Markdown into exports/<dir> (default notes), swapped in whole: <email> [dir]
[no-exit-message]
[positional-arguments]
export-notes email dir="notes":
    @case "$2" in ""|/*|..|../*|*/..|*/../*|.|./*|*/.|*/./*) \
    echo "export-notes: the folder must be a path inside exports/" >&2; exit 1;; esac; \
    mkdir -p exports; \
    docker compose run --build --quiet-build --rm -T --user "$(id -u):$(id -g)" \
        --volume "$PWD/exports:/exports" migrate \
        journey export-notes "$1" "$2" --root /exports

# Dump the database encrypted into backups/<prefix>/ (spec 06); uploads when JOURNEY_BACKUP_BLOB_URL is set
backup prefix="nightly":
    #!/usr/bin/env bash
    set -euo pipefail
    # Made here, or Docker would create the bind mount as root
    mkdir -p backups
    file=$(docker compose run --build --quiet-build --rm --no-deps -T \
        --user "$(id -u):$(id -g)" backup bash /opt/backup/backup.sh {{ quote(prefix) }} | tail -n 1)
    [ -s "backups/$file" ] || { echo "backup: no archive was written" >&2; exit 1; }
    echo "backups/$file"
    if [ -n "${JOURNEY_BACKUP_BLOB_URL:-}" ]; then
        az storage blob upload --auth-mode login --only-show-errors --no-progress \
            --overwrite false --blob-url "${JOURNEY_BACKUP_BLOB_URL%/}/$file" \
            --file "backups/$file" >/dev/null \
            || { rm -f "backups/$file"; echo "backup: the upload failed" >&2; exit 1; }
        echo "backup: uploaded $file"
    fi

# Restore an archive into a throwaway server without network, and check it: <file>
restore-test file:
    #!/usr/bin/env bash
    set -euo pipefail
    : "${JOURNEY_BACKUP_PASSPHRASE:?must be set}"
    [ -f {{ quote(file) }} ] || { echo "restore-test: no file {{ file }}" >&2; exit 1; }
    docker compose build --quiet backup
    docker run --rm --interactive --network none --user postgres \
        --env JOURNEY_BACKUP_PASSPHRASE journey-log-backup \
        bash /opt/backup/restore-test.sh - < {{ quote(file) }}

# Recovery: restore an archive into the empty database at PGHOST (docs/RECOVERY.md): <file>
restore file:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -f {{ quote(file) }} ] || { echo "restore: no file {{ file }}" >&2; exit 1; }
    docker compose build --quiet backup
    docker run --rm --interactive \
        --env PGHOST --env PGPORT --env PGSSLMODE --env PGUSER --env PGPASSWORD --env PGDATABASE \
        --env JOURNEY_RESTORE_PASSWORD --env JOURNEY_BACKUP_PASSWORD --env JOURNEY_BACKUP_PASSPHRASE \
        journey-log-backup bash /opt/backup/restore.sh - < {{ quote(file) }}

# Write a plain copy for any PostgreSQL 17 into exports/copy/ (spec 12): every user's rows, NOT encrypted
copy-export:
    #!/usr/bin/env bash
    set -euo pipefail
    # Made here, or Docker would create the bind mounts as root
    mkdir -p backups exports
    file=$(docker compose run --build --quiet-build --rm --no-deps -T \
        --user "$(id -u):$(id -g)" --volume "$PWD/exports:/exports" \
        backup bash /opt/backup/copy-export.sh | tail -n 1)
    [ -s "exports/$file" ] || { echo "copy-export: no file was written" >&2; exit 1; }
    echo "exports/$file"

# Load a file of copy-export into the empty PostgreSQL 17 database of PGHOST, PGDATABASE, PGUSER and PGPASSWORD: <file>
copy-import file:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -f {{ quote(file) }} ] || { echo "copy-import: no file {{ file }}" >&2; exit 1; }
    docker compose build --quiet backup
    # In a container, localhost is the container: this machine is host.docker.internal
    docker run --rm --interactive --add-host host.docker.internal:host-gateway \
        --env PGHOST --env PGPORT --env PGSSLMODE --env PGUSER --env PGPASSWORD --env PGDATABASE \
        journey-log-backup bash /opt/backup/copy-import.sh - < {{ quote(file) }}

# Run api/backup/checks.sql as journey_backup against JOURNEY_BACKUP_DATABASE_URL
db-checks:
    # The service mounts ./backups: made here, or Docker makes it as root and just backup, run
    # next by the nightly workflow, cannot write to it
    mkdir -p backups
    docker compose run --build --quiet-build --rm --no-deps -T backup bash /opt/backup/checks.sh

# The only way a production migration runs: a backup into pre-migration/, then alembic upgrade head
release-migrate:
    #!/usr/bin/env bash
    set -euo pipefail
    just backup pre-migration
    docker compose run --build --quiet-build --rm --no-deps -T migrate alembic upgrade head

# Compose decides on a terminal from stdout alone, but the password comes from stdin. Without
# -T a piped password fails; without the refusal a typed one is echoed.
[no-exit-message]
[positional-arguments]
_journey *args:
    @if [ ! -t 0 ]; then tty=-T; elif [ -t 1 ]; then tty=; \
    else echo "journey: the output must be a terminal to type a password" >&2; exit 1; fi; \
    docker compose run --build --quiet-build --rm $tty migrate journey "$@"

[working-directory: 'api']
_migration name:
    uv sync --locked --quiet
    last=$(ls migrations/versions | sed -n 's/^\([0-9]\{4\}\)_.*\.py$/\1/p' | sort | tail -n 1); \
    next=$(printf '%04d' "$(expr "${last:-0}" + 1)"); \
    uv run --no-sync alembic revision --rev-id "$next" --message {{ quote(name) }}

# Regenerate api/openapi.json and web/src/client from the API (no database needed)
gen-client:
    {{ if env("IN_DEV", "") == "1" { "just _gen-client" } else { "docker compose run --build --rm --no-deps -T dev just _gen-client" } }}

_gen-client: (_generate "api/openapi.json" "web/src/client")

# The schema and the client generated from it, to the given paths
_generate schema client:
    uv sync --locked --quiet --project api
    pnpm --dir web install --frozen-lockfile --silent
    uv run --no-sync --project api python -m journey_api.export_openapi {{ quote(schema) }}
    schema=$(realpath {{ quote(schema) }}) && client=$(realpath -m {{ quote(client) }}) \
        && cd web && pnpm exec openapi-ts --input "$schema" --output "$client" --silent --no-log-file

# Every check, in the dev container (CI runs the same command)
check:
    {{ if env("IN_DEV", "") == "1" { "just _check" } else { "docker compose run --build --rm -T dev just _check" } }}

_check: _check-api _check-client _check-web

[working-directory: 'api']
_check-api:
    uv sync --locked
    uv run --no-sync ruff format --check .
    uv run --no-sync ruff check .
    uv run --no-sync pyright
    uv run --no-sync pytest

# Generates to a temporary folder: a check must not change the working tree
_check-client:
    #!/usr/bin/env bash
    set -euo pipefail
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    just _generate "$tmp/openapi.json" "$tmp/client"
    drift=0
    diff -u api/openapi.json "$tmp/openapi.json" || drift=1
    diff -ruN web/src/client "$tmp/client" || drift=1
    if [ "$drift" = 1 ]; then
        echo "The generated client is out of date. Run: just gen-client" >&2
        exit 1
    fi

[working-directory: 'web']
_check-web:
    pnpm install --frozen-lockfile
    pnpm exec prettier --check .
    pnpm exec tsc --noEmit
    pnpm exec eslint --max-warnings 0 .
    pnpm exec vitest run
