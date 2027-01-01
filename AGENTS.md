# Journey Log

Python 3.13 API (FastAPI, psycopg 3, Pydantic), Postgres 17, React + TanStack.
Plan: docs/PLAN.md. Specs: docs/specs/. Read the spec of the issue you work on.

## Commands

The host has only Docker, just, git, gh and python3. Project tools run in the `dev` container.

- `just up` | `just up-prod` | `just down` | `just check` | `just migrate` | `just migration "<name>"`
- `just create-user <email> [--timezone <name>]` | `just set-password <email>`: password typed, or on stdin
- `just delete-user <email>`: the user and all their data; the email typed again, or on stdin
- `just backup [nightly|pre-migration]` | `just restore-test <file>` | `just release-migrate` | `just db-checks` | `just restore <file>`: spec 06, docs/RECOVERY.md. Test them with `bash .github/scripts/backup-test.sh`
- `just copy-export` | `just copy-import <file>`: a plain copy for any PostgreSQL 17, spec 12, docs/RECOVERY.md. The file is not encrypted and holds every user's rows. Test them with `bash .github/scripts/copy-test.sh`
- `just seed-local <email>` applies the personal seed file. Only its owner runs it, never an agent
- `just export-notes <email> [dir]`: study notes as Markdown into the gitignored `exports/<dir>` (default `notes`)
- `just gen-client` after changing a route or Pydantic model; commit its output. `just check` fails while it is out of date
- Route function names are unique: they name the client's functions
- Single test: `DEV_UID=$(id -u) docker compose run --rm dev uv run --project api pytest api/tests/path.py::test_name`
- Change API dependencies: edit `api/pyproject.toml`, then `DEV_UID=$(id -u) docker compose run --rm dev uv lock --project api`
- Change web dependencies: edit `web/package.json`, then `DEV_UID=$(id -u) docker compose run --rm --no-deps dev pnpm --dir web install --no-frozen-lockfile`
- Port 8000, 5432 or 5173 taken? `JOURNEY_API_PORT=8001 JOURNEY_DB_PORT=5433 JOURNEY_WEB_PORT=5174 just up`
- Port 8080 taken? `JOURNEY_NGINX_PORT=8081 just up-prod`
- After editing `api/bootstrap/`: `docker compose exec db bash /docker-entrypoint-initdb.d/00_roles.sh`
- Tests rebuild `journey_test` from zero; do not run `just check` twice at once

## Rules

- IMPORTANT: all data access goes through app.* SQL functions. No SQL against tables from Python.
- Every tenant table: ENABLE + FORCE RLS + tenant_isolation policy + cross-tenant test.
- Functions never take a user id; use app.current_user_id().
- Migrations are append-only. Never edit one that is merged.
- web/src/client/ is generated. Never edit it; run just gen-client.
- Pyright strict must pass. No `# type: ignore` without a comment saying why.
- api/seeds/local/ is personal data. Never read, commit or print it.

## Workflow

- Work one GitHub issue at a time, on a branch named phase-N/<slice>, and open a PR. Never push to main.
- Done = just check passes and the tenant-reviewer subagent reports no gaps.
