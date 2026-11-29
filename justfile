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

[working-directory: 'api']
_migration name:
    uv sync --locked --quiet
    last=$(ls migrations/versions | sed -n 's/^\([0-9]\{4\}\)_.*\.py$/\1/p' | sort | tail -n 1); \
    next=$(printf '%04d' "$(expr "${last:-0}" + 1)"); \
    uv run --no-sync alembic revision --rev-id "$next" --message {{ quote(name) }}

# Every check, in the dev container (CI runs the same command)
check:
    {{ if env("IN_DEV", "") == "1" { "just _check" } else { "docker compose run --build --rm -T dev just _check" } }}

_check: _check-api _check-web

[working-directory: 'api']
_check-api:
    uv sync --locked
    uv run --no-sync ruff format --check .
    uv run --no-sync ruff check .
    uv run --no-sync pyright
    uv run --no-sync pytest

[working-directory: 'web']
_check-web:
    pnpm install --frozen-lockfile
    pnpm exec prettier --check .
    pnpm exec tsc --noEmit
    pnpm exec eslint --max-warnings 0 .
