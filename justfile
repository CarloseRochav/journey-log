# Containers that write to the repo run as the host user
export DEV_UID := `id -u`

[private]
default:
    @just --list

# Start the stack
up:
    docker compose up --build --detach

# Stop the stack; never removes volumes
down:
    docker compose down

# Every check, in the dev container (CI runs the same command)
check:
    {{ if env("IN_DEV", "") == "1" { "just _check" } else { "docker compose run --build --rm -T dev just _check" } }}

[working-directory: 'api']
_check:
    uv sync --locked
    uv run --no-sync ruff format --check .
    uv run --no-sync ruff check .
    uv run --no-sync pyright
    uv run --no-sync pytest
