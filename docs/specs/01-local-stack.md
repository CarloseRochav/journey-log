# Spec 01: Local stack

Phase 1 of [PLAN.md](../PLAN.md). Written 2026-11-28 from an interview; every question and decision is in the [decision log](#decision-log).

## Goal

`docker compose up` on a clean machine gives a page that shows the API's health status, and that status proves the whole chain: browser → Vite proxy → FastAPI → `journey_api` role → `app.*` function → Postgres.

## Out of scope

- Users, sessions, login, `app.current_user_id()`, RLS policies (phase 2). Phase 1 creates no tenant tables.
- Journal tables, metrics, seed data. `just seed-local` arrives in phase 3 with the tables it fills.
- Charts, TanStack Query features beyond the health hook, shadcn/ui.
- Azure, Neon, GHCR pushes, Bicep (phase 6). The nginx image is built and smoke-tested, not published.
- `.claude/skills/`, `api/CLAUDE.md` and `web/CLAUDE.md`: in the plan, but not part of slice 01's agent setup.

## Prerequisites (once, by hand)

The repo lives in the WSL filesystem, not on `C:\`.

1. Docker Desktop → Settings → Resources → WSL integration → enable **Ubuntu**. On 2026-11-28 `docker` was not found inside the distro.
2. In Ubuntu: install `just` and `gh`, then run `gh auth login`. `git` is already there. Python, uv, Node and pnpm are **not** needed on the host.
3. `git clone https://github.com/CarloseRochav/journey-log.git ~/code/journey-log`
4. Copy the gitignored `api/seeds/local/` from the old `C:\` folder; a clone does not include it.
5. VS Code with the WSL and Dev Containers extensions.

## Design

### Files

```text
journey-log/
├─ .devcontainer/{devcontainer.json, Dockerfile}
├─ .gitattributes                  # * text=auto eol=lf
├─ .github/workflows/ci.yml
├─ AGENTS.md                       # rules + commands
├─ CLAUDE.md                       # one line: @AGENTS.md
├─ README.md
├─ .claude/
│  ├─ settings.json                # permissions + hooks
│  ├─ hooks/                       # scripts the hooks call
│  └─ agents/{tenant-reviewer,sql-reviewer,test-writer}.md
├─ docker-compose.yml
├─ .env.example                    # optional overrides only
├─ justfile
├─ api/
│  ├─ pyproject.toml, uv.lock, Dockerfile, .dockerignore, alembic.ini, openapi.json
│  ├─ bootstrap/00_roles.sh        # run by the postgres superuser
│  ├─ migrations/{env.py, versions/0001_baseline.py, versions/0002_health.py}
│  ├─ sql/functions/health_check.sql
│  ├─ src/journey_api/{main,config,db,export_openapi}.py
│  ├─ src/journey_api/health/{router,service,schemas}.py
│  └─ tests/
└─ web/
   ├─ package.json, pnpm-lock.yaml, vite.config.ts, openapi-ts.config.ts
   ├─ Dockerfile, .dockerignore, nginx.conf
   └─ src/{routes/, client/ (generated), components/}
```

`api/.dockerignore` must list `seeds/local`, so personal seed data can never be baked into an image.

### Compose services

All published ports bind to `127.0.0.1`.

| Service | Build / image | Notes |
| --- | --- | --- |
| `db` | `postgres:17` | Named volume, healthcheck, mounts `api/bootstrap/` at `/docker-entrypoint-initdb.d`; port 5432 |
| `migrate` | `api` | `alembic upgrade head` as `journey_owner`; `depends_on: db (service_healthy)`; exits 0 |
| `api` | `api` | uvicorn `--reload`, source bind-mounted; `depends_on: migrate (service_completed_successfully)`; healthcheck on `/api/health` (from slice 03); runs as `journey_api`; port 8000 |
| `web` | `web`, target `dev` | Vite, source bind-mounted, `node_modules` in a named volume; healthcheck on `/`; proxies `/api` → `api:8000`; port 5173 |
| `dev` | `.devcontainer/Dockerfile` | Profile `tools`. Python 3.13, uv, Node, pnpm, just. Used by the dev container **and** by `just check`; `depends_on: db (service_healthy)` from slice 02 |
| `web-nginx` | `web`, target `prod` | Profile `prod`; `depends_on: api`. Serves the build and proxies `/api` to the `api` service; port 8080. The `prod` profile reuses the `api` service; only the web side differs from dev |

- Dev passwords have defaults in Compose (`${JOURNEY_API_PASSWORD:-dev}`), so no `.env` step stands between clone and `up`. They are for localhost only.
- The `api` and `web` healthchecks are what `docker compose up --wait` waits on, next to `db`'s; `migrate` counts as ready when it exits 0.
- The Python environment lives at `/opt/venv` (`UV_PROJECT_ENVIRONMENT`), outside the bind mount.
- Containers that write to the repo run as a non-root user with a `UID` build arg (default 1000; CI passes its own).

### Commands

| Command | Does |
| --- | --- |
| `just up` / `just down` | Start / stop the stack. `down` never passes `-v` |
| `just up-prod` | `docker compose --profile prod up --build web-nginx`: nginx + api, with `db` and `migrate` as dependencies, without Vite |
| `just migrate` / `just migration "<name>"` | Upgrade to head / create a revision |
| `just gen-client` | Export `api/openapi.json` from the app (no server or DB needed), then regenerate `web/src/client` |
| `just check` | ruff format check, ruff, pyright, pytest, client drift check, `tsc --noEmit`, eslint, all in the `dev` container |

`just check` on the host runs `docker compose run --rm dev just _check`. Inside the dev container (`IN_DEV=1`) it runs `_check` directly, since Docker is not available there. The drift check regenerates the client and fails if `api/openapi.json` or `web/src/client` change.

### Agent setup

Content comes from PLAN.md, "Claude Code setup". Adjusted where the plan assumes tools on the host:

- **`AGENTS.md`**: the plan's skeleton. The single-test command runs in the `dev` container, because the host has no uv. The workflow section adds: one branch and one PR per issue, never push to `main`.
- **`CLAUDE.md`**: exactly one line, `@AGENTS.md`.
- **`.claude/settings.json`**: the plan's allow and deny lists, and three hooks:

| Hook | Does | When it cannot run |
| --- | --- | --- |
| PostToolUse `Edit\|Write` | `ruff format` + `ruff check --fix` on `.py`; `prettier` on `.ts`/`.tsx` | Skips quietly: `ruff` until `api/` exists, `prettier` until slice 04 |
| PreToolUse `Edit\|Write` | Exit 2 for `web/src/client/**`, and for a file in `api/migrations/versions/` that exists on `origin/main` (that is what "merged" means) | Fails closed: if it cannot decide, it exits 2 |
| Stop | `just check`; exit 2 with the output while it fails | Exits 0 until the `justfile` has a `check` recipe |

- Hook scripts use the standard library of the system `python3` (present in this Ubuntu; `jq` is not) and run project tools in the `dev` container on the host, or directly when `IN_DEV=1`.
- The PreToolUse hook sees only the Edit and Write tools. A shell command can still write those files; the drift check (slice 05) and PR review cover that.
- **Subagents** `tenant-reviewer`, `sql-reviewer` and `test-writer`, with the tools and checks listed in the plan.

### CI and branch rules

`ci.yml` runs on pull requests and on pushes to `main`, with `permissions: contents: read`.

- Job `check` runs `just check` in the `dev` container, the same command as locally. It also fails if any file under `api/seeds/local/` is tracked.
- Each later slice extends what it covers: 02 adds Postgres and the database tests, 03 the health tests, 04 the web checks, 05 the client drift check, 06 a second job for clean-machine acceptance and the prod web image.
- From slice 01 on, work happens on a branch per issue and lands through a PR. Nobody pushes to `main`.
- After CI's first green run, a ruleset on `main` enforces this: a PR is required (0 approvals, since a sole maintainer cannot approve their own) and the `check` job must pass. No bypass actors. The `gh` command is shown to the user and approved before it runs.

### Database roles and bootstrap

`api/bootstrap/00_roles.sh` runs as the superuser and is safe to run twice:

- Creates `journey_owner` and `journey_api`, both `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`.
- Creates databases `journey` and `journey_test`, owned by `journey_owner`.
- `REVOKE ALL ON DATABASE ... FROM PUBLIC`; `GRANT CONNECT` to `journey_api`.

Docker runs init scripts **only on an empty volume**. After editing this file, rerun it by hand.

Migration `0001_baseline`, as `journey_owner`:

```sql
CREATE SCHEMA app;
REVOKE ALL ON SCHEMA app FROM PUBLIC;
GRANT USAGE ON SCHEMA app TO journey_api;
-- Must be global: a per-schema REVOKE cannot undo the built-in PUBLIC grant
ALTER DEFAULT PRIVILEGES FOR ROLE journey_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
```

Each function file ends with its own `GRANT EXECUTE ... TO journey_api`. Alembic's version table stays in `public`, so schema `app` holds only application objects and the future RLS catalog test needs no exception for it.

### Health function and endpoint

```sql
CREATE OR REPLACE FUNCTION app.health_check()
RETURNS boolean                     -- true when a migration has been applied
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$ SELECT EXISTS (SELECT 1 FROM public.alembic_version) $$;

GRANT EXECUTE ON FUNCTION app.health_check() TO journey_api;
```

```python
class Health(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "unavailable"]
```

`GET /api/health` → 200 with exactly `{"status": "ok", "db": "ok"}`, or 503 with exactly `{"status": "degraded", "db": "unavailable"}` (also when the function returns false). It is unauthenticated and stays so when auth arrives in phase 2, so it returns these two fields only: no revision, time, version or error text. Both responses are declared, so the generated client types both. The pool opens without waiting (`pool.open(wait=False)`) and the check uses a 2 s timeout: the API starts, and answers 503, with the database down. `prepare_threshold=None` from the start, as Neon will need it.

### Web

- Vite, React, TypeScript `strict`, Tailwind v4, TanStack Router (file-based) and Query.
- `/` uses the generated TanStack Query hook and shows four states: loading, ok, degraded (503), unreachable (network error). It refetches every 10 s.
- Multi-stage `Dockerfile`: `dev` (Vite), `build` (`pnpm build`), `prod` (nginx with only the built files).
- `nginx.conf`, installed as a template in `/etc/nginx/templates/` so only the API address varies per environment (`API_UPSTREAM=http://api:8000` in Compose; set in phase 6 for Azure):

```nginx
server {
  listen 80;
  root /usr/share/nginx/html;

  location /api/ {
    proxy_pass ${API_UPSTREAM};        # no trailing path: /api/ prefix is kept
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
  location / { try_files $uri $uri/ /index.html; }   # SPA fallback
}
```

## Slices

One GitHub issue, one branch `phase-1/<slice>` and one PR each, in order.

### 01 · Agent setup, API skeleton, container `just check` and CI

**Branch** `phase-1/01-api-skeleton` · **Depends on** prerequisites

- [Agent setup](#agent-setup): `AGENTS.md`, `CLAUDE.md`, `.claude/settings.json`, hook scripts and the three subagents.
- `.gitattributes`, `.devcontainer/`, `justfile`, `api/` project, `docker-compose.yml` with `api` and `dev`.
- [CI](#ci-and-branch-rules): `ci.yml` with the `check` job, including the `api/seeds/local/` guard.
- FastAPI app with settings and a temporary `GET /api/ping` → `{"status": "ok"}`, replaced in slice 03.

**Verify**

- `docker compose up api`, then `curl localhost:8000/api/ping` returns 200; `/docs` loads.
- `just check` passes on the host and inside the dev container.
- A deliberate type error makes `just check` fail.
- Editing a route in WSL reloads the API.
- `docker build ./api` with a file in `api/seeds/local/` leaves no such file in the image.
- Editing a badly formatted `.py` file through the agent leaves it formatted.
- The PreToolUse script exits 2 for a path under `web/src/client/`, for a migration that exists on `origin/main` (simulated in a throwaway repo) and for malformed input, and exits 0 for a new migration.
- The Stop hook does nothing without a `check` recipe, and holds the turn on a deliberate type error.
- The three subagents are listed in Claude Code.
- CI is green on the PR, and fails on a deliberately broken test and on a tracked file under `api/seeds/local/` (a dummy file; both reverted before merge).
- After CI's first green run: the ruleset on `main` exists, requiring a PR and the `check` job. Its `gh` command was shown to the user and approved before running, and `gh api repos/{owner}/{repo}/rulesets` lists it as active.

### 02 · Database, roles and Alembic baseline

**Branch** `phase-1/02-database` · **Depends on** 01

- `db` and `migrate` services, bootstrap script, Alembic, `0001_baseline`.
- `just migrate`, `just migration`; pytest fixture that migrates `journey_test` and refuses any other database name.
- CI: `dev` waits for `db`, so the `check` job runs these tests against real Postgres.

**Verify** (pytest, against the real database)

- Neither role has `rolsuper`, `rolbypassrls` or `rolcreaterole`.
- `journey_api` can use schema `app` but cannot create objects in it, or read a table created there by the owner.
- A new function without a `GRANT` cannot be executed by `journey_api`.
- `upgrade head` twice is a no-op; the bootstrap script runs twice without error.

### 03 · `GET /api/health` through `app.health_check()`

**Branch** `phase-1/03-health` · **Depends on** 02

- Function file, migration `0002_health`, pool in the app lifespan, health router, `api` healthcheck; remove `/api/ping`. The route has no auth dependency.
- CI: the health tests run in the `check` job.

**Verify**

- pytest, without credentials: 200 with a body equal to `{"status": "ok", "db": "ok"}`; 503 with the declared body when the pool cannot connect.
- pytest: `journey_api` can execute `app.health_check()` but cannot read `public.alembic_version`.
- Editing `0001_baseline` through the agent is blocked by the PreToolUse hook (the first real merged migration).
- `docker compose stop db` → 503 within about 2 s; `docker compose start db` → 200 without restarting the API.

### 04 · Web shell

**Branch** `phase-1/04-web-shell` · **Depends on** 01

- `web/` project, `web` and `web-nginx` services (profile `prod`), `just up-prod`, multi-stage Dockerfile (`dev` / `build` / `prod`), `nginx.conf` with SPA fallback and `/api` proxy, root layout and `/` route with placeholder text.
- `tsc`, eslint and prettier check added to `just check`, and so to CI. The prettier hook becomes active.

**Verify**

- `http://localhost:5173` loads, and editing a component hot-reloads.
- `just up-prod` serves the app on 8080; refreshing a deep path returns the SPA, not a 404.
- An API route (`/api/ping`, or `/api/health` once slice 03 is merged) answers through 8080, and an unknown `/api/...` path returns the API's JSON 404, not `index.html`.
- A deliberate TypeScript error makes `just check` fail.

### 05 · Generated client and health status page

**Branch** `phase-1/05-client-status-page` · **Depends on** 03, 04

- `export_openapi.py`, hey-api with the TanStack Query plugin, `just gen-client`, committed output, drift check, the health page.
- CI: the drift check runs in the `check` job.
- README with prerequisites and quick start.

**Verify**

- The page shows ok, degraded (stop `db`) and unreachable (stop `api`), and recovers.
- Renaming a field in `Health` without `just gen-client` fails the drift check; after regenerating, `tsc` fails where the page uses it.
- The same page works through nginx on 8080.

### 06 · Clean-machine acceptance and prod web image

**Branch** `phase-1/06-acceptance` · **Depends on** 05

- A second CI job, `acceptance`: on a fresh runner with no `.env` and empty volumes, `docker compose up --wait`, then `curl --fail` `/api/health` through Vite (5173).
- The same job builds the prod web image: `docker build --target prod ./web`.

**Verify**

- `acceptance` is green on the PR, and the curl returns `{"status": "ok", "db": "ok"}`.
- It fails on a deliberately broken migration and on a deliberately broken web build (both reverted before merge).

## Decision log

"Reasoning" for an answered question is the justification behind the option as it was presented, or the user's own words where quoted as such; the user did not state reasons otherwise.

### Questions asked

| # | Question | Options offered | Decision | Reasoning and consequences |
| --- | --- | --- | --- | --- |
| 1 | Which GitHub repo? (none existed) | Private `journey-log` (recommended); private `Personal_Journey_Log`; public `journey-log`; user creates it | **Public `journey-log`** | Name matches the plan's layout. The recommendation was private; the user chose public, after being told the plan would be visible. Led to Q11 |
| 2 | Where are DB roles created? | Superuser bootstrap script (recommended); in the migration with `CREATEROLE` | **Bootstrap script** | Keeps the owner role minimal and passwords out of migrations; the same split works on Neon. Cost: init scripts run only on an empty volume. Deviates from the plan, which puts roles in the Alembic baseline |
| 3 | What does health verify? | API + DB via function (recommended); API only; live + ready split | **API + DB via function** | Proves roles, pool, grants and migrations in one request and follows the functions-only rule. Response narrowed by 18. A live/ready split can come in phase 6 |
| 4 | Where do `just check` and tooling run? | Host tools + Docker DB (recommended); all in containers; WSL Ubuntu | **Everything in containers** | The host needs only Docker, just, git and gh, and CI uses the same image. Cost: slower runs, and the editor needs Q5 |
| 5 | How does the editor get types? | Dev container (recommended); host mirror; no editor support | **Dev container** | One toolchain for editor, check and CI; keeps Pyright strict in VS Code, a phase 0 goal |
| 6 | How does hot reload work from Windows? | Compose watch (recommended); bind mount + polling; move repo into WSL | **Move repo into WSL** | Native file events and fast mounts, and it keeps the plan's "source mounted". Cost: the working folder leaves `C:\`, and WSL integration must be enabled |
| 7 | Commit the generated client? | Commit + drift check (recommended); generate only | **Commit + drift check** | API changes are visible in PR diffs, and web builds need no running API. The drift check stops stale output |
| 8 | How is phase 1 sliced? | 6 slices (recommended); 4 larger; CI first | **6 slices** | Each is small enough to review while learning, and ends in something runnable. Consequence at the time: PRs 01–05 gated by local `just check` only. Superseded by 16 |
| 9 | Which database do tests use? | Separate `journey_test` (recommended); throwaway container | **Separate `journey_test`** | Fast, and isolated from journal data; the fixture refuses any other database |
| 10 | What happens to the plan file? (it was not at `docs/PLAN.md`) | Rename (recommended); copy; leave | **Rename to `docs/PLAN.md`** | One source of truth, at the path the prompts and planned `AGENTS.md` expect |
| 11 | What goes in the first public push? | Plan + spec; spec only; redacted plan + spec; make it private | **Custom answer:** generalise the plan in place, keep the tracker as a generic feature, move personal seed data to gitignored `api/seeds/local/` (applied by `just seed-local`), then push plan + spec; grep and show the result before pushing | The user's instruction. Effect: agents in a fresh clone still get the full plan, while personal values stay local. Because git history is permanent, this was done before the first commit |
| 12 | How far does the web image go? | Dev target only (recommended); dev + nginx stages | **Dev + nginx stages** | Proves production parity early, including the `/api` proxy; costs more build and CI time in this phase. The user then specified it: multi-stage Dockerfile, `nginx.conf` with `try_files` fallback and `/api` proxy, CI building the `prod` target, a Compose `prod` profile running nginx + api |
| 13 | Grep is clean: publish the repo and open the issues? | Yes; yes, minus the author mention in the plan byline; not yet | **Yes, minus the author mention** | The grep over the files to be pushed found no personal terms. Publishing cannot be undone, so it was confirmed after the result was shown |
| 14 | User instruction after publishing, not a question | n/a | **Phase 2 done criteria gain:** log in, refresh a deep route and log out through the nginx profile | No reason stated. Effect: cookies and SPA fallback are tested behind the real proxy before production. Added to PLAN.md |

| 15 | User instruction before #1, not a question | n/a | **Agent setup moves into slice 01** | No reason stated. Effect: rules, hooks and reviewers exist before the first feature slice. Replaces the plan's separate prompt |
| 16 | User instruction before #1, not a question | n/a | **CI moves into slice 01; each later slice extends it; slice 06 narrows** to clean-machine acceptance in CI (`docker compose up --wait` + curl `/api/health`) and the prod web image build | No reason stated. Effect: every PR is gated by CI. Supersedes the consequence noted in 8 |
| 17 | User instruction before #1, not a question | n/a | **Ruleset on `main`** after CI's first green run, requiring a PR and the CI check; `gh` command shown first. Branch per issue and PR from #1 on; never push to `main` | No reason stated. Effect: GitHub enforces the branch rule |
| 18 | User instruction before #1, not a question | n/a | **`/api/health` stays unauthenticated and returns only `{"status": "ok", "db": "ok"}`** | No reason stated. Effect: the public endpoint reveals no revision or DB time, and the page loses both |

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| `nginx.conf` is installed as a template with `API_UPSTREAM` | The API address differs between Compose and Azure; one file serves both |
| The `prod` profile reuses the dev `api` service | Parity is needed where the proxy and static build differ; the final API image is still built in CI |
| `/api/health` rather than the plan's `/health` | The frontend proxies only `/api/*`; one path works through Vite, nginx and directly |
| Explicit `GRANT EXECUTE` per function, with PUBLIC's default revoked | Postgres grants EXECUTE to PUBLIC by default. Default grants to `journey_api` would also expose CLI-only functions such as the plan's `user_create` |
| `health_check()` returns `boolean` and reads `alembic_version` | Keeps the proof that grants, `SECURITY DEFINER` and migrations work, without returning the revision |
| The 503 body is `{"status": "degraded", "db": "unavailable"}` | The instruction gives only the healthy body; this keeps the same two fields |
| The `api/seeds/local/` guard moves to slice 01, the README to slice 05 | Slice 06 was narrowed. The guard belongs with the first CI job; the quick start is complete once the page exists |
| CI does not curl through nginx (8080) or run the prod profile | Follows from narrowing 06. Slices 04 and 05 still verify nginx by hand |
| The manual fresh-clone check is replaced by the `acceptance` job | Slice 06 is now clean-machine acceptance in CI |
| Only the `check` job is required by the ruleset | It is the only CI job when the ruleset is created; requiring `acceptance` later means updating the ruleset |
| Hook scripts in stdlib `python3`, tools run in the `dev` container | The host has no uv, Node or `jq`; consistent with 4 |
| Alembic version table in `public` | Keeps schema `app` clean for the RLS catalog test |
| Default dev passwords in Compose, ports on `127.0.0.1` | The done-when is a bare `docker compose up`; localhost binding limits the exposure |
| A shared `dev` image for the dev container and `just check` | Editor and gate cannot drift apart |
| `seeds/local` in `.dockerignore`, plus a CI guard | `.gitignore` does not stop Docker from copying the file into an image |
| Seed file is data (TOML), not SQL | The tables and functions it feeds do not exist until phases 2–3 |
| `just seed-local` deferred to phase 3 | Nothing to seed in phase 1; recorded in PLAN.md's phase 3 row |
| Example dates in the plan changed as well | The Nov 1 / Nov 28 example could have been a real start date; the replacement gives the same count |
| Repo-local git author uses the GitHub noreply address | The repo is public, and the global git config has a real address |
| `docs/specs/`, `docs/PLAN.md` and `.gitignore` only in the first commit | `.gitignore` is what keeps the seed file out; everything else belongs to slice 01 |
