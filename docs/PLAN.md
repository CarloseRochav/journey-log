# Personal Journey Log — Build Plan

Nov 28, 2026

## Overview

Build a single-user journal API in typed Python (FastAPI + Pydantic + Pyright strict) over Postgres, where every read and write goes through a Postgres function, with a React/TanStack dashboard on top. Production (Neon + Azure Container Apps) is phase 6; everything before it runs in Docker on your machine, and phase 7 (study notes) builds on it.

**What the app does**

- Daily entries, several per date, each with its time ([spec 13](specs/13-entry-time-history.md)): free text (markdown), tags.
- Metrics you define yourself (sleep hours, mood 1-5, study minutes, gym yes/no) and log on each entry.
- KPIs on top of metrics: an aggregation, a period and a target, e.g. "average sleep per week >= 7 h".
- Dashboards: time series, streaks, period comparisons, all computed in SQL.
- Study notes (phase 7): a tree of fields, topics and subtopics (e.g. Networking > Transport layer > TCP handshake) with dated notes in markdown under any node, full-text search, and an export to Markdown files.

**Guiding decisions**

1. **The database owns the logic.** Tables are private; the API's database role can only `EXECUTE` functions. Python validates input, handles auth and shapes HTTP — it never writes raw `INSERT`/`SELECT` against tables.
2. **Types end to end.** SQL function return types → Pydantic models (checked by Pyright) → OpenAPI → generated TypeScript client → React. A renamed column breaks the build, not production.
3. **Boring, mainstream tools.** Each pick below is the default in its ecosystem, so docs, examples and AI agents have the most material to draw on — except where the default fits your design worse, which is called out.
4. **Same origin.** The frontend serves `/api/*` through a proxy, so login can use a plain httpOnly cookie with no CORS or token storage in the browser.

## Stack decisions

Python gets TypeScript-style safety from three pieces working together: type hints in the code, Pydantic validating data at runtime, and Pyright in strict mode checking everything before it runs.

### Backend (Python)

| Concern | Pick | Why this one | Runner-up / rejected |
| --- | --- | --- | --- |
| Package & env manager | **uv** | One tool for Python versions, venvs, deps and lockfile (`uv.lock`) — the closest thing to `npm`/`pnpm`. Fast, now the default for new projects. | Poetry, pip + venv (slower, more moving parts) |
| Web framework | **FastAPI** | The default Python API framework; \~4.5M daily downloads. Routes are typed functions; it generates OpenAPI automatically, which feeds the TS client. | Litestar: faster and more structured, but much smaller community — fewer answers when you are learning |
| Validation / DTOs | **Pydantic v2** + **pydantic-settings** | Built into FastAPI. Think zod + class-validator: models are classes, validated at runtime, understood by the type checker. Settings load from `.env` typed. | dataclasses (no validation) |
| Type checker | **Pyright, strict mode** | Gives the strictest, most TypeScript-like checking; same engine as VS Code's Pylance, so editor and CI agree. | mypy (industry classic, a bit looser and slower); **ty** from Astral — still beta (0.0.x, no stable API), revisit when it hits stable |
| Lint + format | **Ruff** | ESLint + Prettier in one binary. | flake8 + black + isort |
| Postgres driver | **psycopg 3** (async) + **psycopg\_pool** | Ships its own type hints; `class_row` maps a function's result row straight into a Pydantic model; works with PgBouncer poolers (Neon) by setting `prepare_threshold=None`. | asyncpg: faster in raw benchmarks, but untyped records and prepared-statement issues behind poolers. Speed is irrelevant for one user. |
| ORM | **None** | Your rule is "functions for all reads and writes", so an ORM would only add a second, unused model layer. Calls look like `SELECT * FROM app.entry_create(%(payload)s)`. | SQLAlchemy 2.0 — the right pick if you were writing queries in Python |
| Migrations | **Alembic**, SQL-only | The Python standard. You skip autogenerate (it reads ORM models you will not have) and each revision runs plain `.sql` files with `op.execute`. Tables go in versioned migrations; functions live in `sql/functions/*.sql` as `CREATE OR REPLACE` and get re-applied by a migration when they change. | dbmate: pure-SQL and simpler, but a Go binary outside the Python toolchain |
| Auth | **pwdlib\[argon2\]** + opaque session tokens | passlib is unmaintained and breaks on Python 3.13; pwdlib is its modern replacement. A random token in an httpOnly cookie, stored hashed in a `sessions` table, is simpler and more revocable than JWT for one user on one origin. | fastapi-users (maintenance mode, built around an ORM); JWT (no logout without a deny-list) |
| Tests | **pytest** + **pytest-asyncio** + **httpx** | Standard trio. Tests run against the real Postgres container, because the logic lives in SQL. | — |
| Server | **uvicorn** | Default ASGI server for FastAPI. | — |

### Frontend

| Concern | Pick | Why |
| --- | --- | --- |
| Build | **Vite** + React + TypeScript (`strict`) | Static SPA; no SSR needed for a private app. TanStack Start would add a Node server you do not need. |
| Routing | **TanStack Router** (file-based) | Typed routes and typed search params — perfect for dashboard filters like `?from=2026-11-01&bucket=week`. |
| Server state | **TanStack Query** | Caching, refetch and mutations for every API call. |
| API client | **@hey-api/openapi-ts** with the TanStack Query plugin | FastAPI's own docs recommend it. Generates types, SDK functions and query hooks from `/openapi.json`; optional Zod schemas for forms. |
| Tables / forms | **TanStack Table**, **TanStack Form** | Entry list with sorting/filtering; entry editor with metric inputs. |
| Styling | **Tailwind CSS v4** (+ shadcn/ui components, optional) | Your choice; shadcn gives accessible inputs, dialogs and date pickers you own as code. |
| Charts | **Recharts** | Most-used React chart library; covers line, bar and area. Swap for ECharts only if you need heatmaps (a year-in-pixels view). |

### Infrastructure

| Concern | Pick |
| --- | --- |
| Local | Docker Compose: `db`, `migrate` (one-shot), `api`, `web` |
| Database (prod) | **Neon** (reasoning in the Production section) |
| Hosting (prod) | Azure Container Apps, two apps in one environment |
| Images | GitHub Container Registry (free) instead of Azure Container Registry |
| IaC / CI | Bicep + GitHub Actions with OIDC login to Azure |

## Architecture

Three layers, each with one job: the browser renders, FastAPI authenticates and validates, Postgres stores and computes.

&#91;embedded content: architecture · 2 containers, 1 database, 1 migration job\]

Only the `web` container is public; it forwards `/api` to the internal `api` container, so the browser sees one origin. Locally, Vite's dev proxy plays nginx's role and Compose replaces Container Apps.

**One request, end to end** ("show my weekly sleep average"):

1. React calls the generated hook `useMetricSeriesQuery({ metricId, bucket: 'week' })`.
2. nginx forwards `GET /api/metrics/{id}/series?bucket=week` with the session cookie.
3. FastAPI's `current_user` dependency hashes the cookie token and calls `app.session_get`; then get\_conn opens a transaction and sets app.user\_id and the time zone, and Pydantic validates the query params.
4. The service calls `app.metric_series(...)`; rows come back as `SeriesPoint` models.
5. FastAPI serialises them with the declared response model; Recharts draws the line.

The OpenAPI schema FastAPI publishes is the contract: `just gen-client` turns it into the TypeScript types and hooks the browser uses.

## Data model

Metrics are rows, not columns: you define a metric once, then log numeric values against entries, so adding "water intake" next month needs no migration and every metric aggregates with the same SQL.

| Table | Key columns | Purpose |
| --- | --- | --- |
| `users` | id, email, password\_hash, timezone (IANA name, e.g. `Etc/UTC`) | One row today; keeps the door open |
| `sessions` | id, user\_id, token\_hash, expires\_at, last\_seen\_at | Login sessions; logout = delete row |
| `login_attempts` | email\_hash, failed\_at (the last 5), expires\_at | Login rate limit, per email |
| `login_ip_attempts` | ip\_hash (HMAC, keyed by the API), failed\_at (the last 20), expires\_at | Login rate limit, per client address (phase 6) |
| `entries` | id, user\_id, entry\_date (`date`), entry\_time (null is unknown), is\_day\_log (the entry quick log writes to, one per user and date at most), title, body (markdown), created\_at, updated\_at | The journal itself |
| `entry_revisions` | id, user\_id, entry\_id, changed\_at, changes (`jsonb`: each changed field, from and to) | What was edited in an entry, and when ([spec 13](specs/13-entry-time-history.md)) |
| `tags`, `entry_tags` | name / (entry\_id, tag\_id) | Free grouping: work, health, study |
| `metric_definitions` | id, user\_id, key, name, unit, kind (`number`, `integer`, `boolean`, `scale`, `duration`), min, max, default\_agg, archived, show\_on\_dashboard | What you track |
| `entry_metrics` | (entry\_id, metric\_id), value `numeric` | One value per metric per entry; boolean = 0/1, duration = minutes |
| `kpis` | id, user\_id, metric\_id, name, period (`day`/`week`/`month`), agg (`sum`/`avg`/`min`/`max`/`count`), target, direction (`higher_is_better`/`lower_is_better`) | Goals on top of metrics |

**Later:** `dashboards` and `dashboard_widgets` (saved layouts with widget type, metric/kpi id, config `jsonb`, and position). Phase 4 builds a single dashboard from a typed widget list in code using the same config shape, so saved layouts can slot in later without rewriting widgets.

### Starter metrics (seeded in phase 3)

`user_create` seeds this set for each new user, and the migration adds it for existing users, so the quick-log form works on day one; rename, archive or add metrics later from the settings page with no code change.

| Key | Kind | Unit / range | Default aggregation |
| --- | --- | --- | --- |
| `sleep_hours` | number | hours, 0–14 | avg |
| `sleep_quality` | scale | 1–5 | avg |
| `mood` | scale | 1–5 | avg |
| `energy` | scale | 1–5 | avg |
| `exercised` | boolean | 0/1 | sum (days per period) |
| `exercise_minutes` | duration | minutes | sum |
| `deep_work_minutes` | duration | minutes, study + focused coding | sum |

### Abstinence tracker

Track abstinence with a start date plus lapse events, not a daily yes/no: an unlogged day counts as abstinent, so skipping the journal for three days never breaks or blurs your count.

| Table | Key columns | Purpose |
| --- | --- | --- |
| `abstinence_trackers` | id, user\_id, name (e.g. `Sugar`), started\_on `date`, active, craving\_metric\_id | One row per thing you are abstaining from; reusable later for anything else |
| `abstinence_lapses` | id, user\_id, tracker\_id, lapse\_on `date`, note, voided\_at, void\_reason | Logged only if a use happens. A mistake is voided, not deleted, and can be un-voided; only Undo, within 60 s of logging, deletes |

A tracker can be paired with a daily craving metric: scale 0–5 (0 = none), default aggregation avg. Over weeks it shows whether cravings fade, which the day count alone cannot. It is defined per user, not part of the shared starter set.

**Personal seed data stays out of git.** Tracker name, start date, time zone and craving metric live in the gitignored `api/seeds/local/personal.toml`, applied by `just seed-local <email>`; `api/seeds/personal.example.toml` shows its shape. Migrations and committed files contain only neutral data.

| Before (daily boolean) | After (start date + lapses) |
| --- | --- |
| Must log "didn't use" every day; a missed day is ambiguous | Nothing to log on a good day; the count keeps running |
| A lapse erases the visible streak | A lapse resets the current streak; started\_on, longest streak and total history stay |

```sql
-- Days since start, longest streak and lapses, computed from boundary dates
CREATE OR REPLACE FUNCTION app.abstinence_status(p_tracker_id uuid)
RETURNS TABLE (started_on date, current_days int, longest_days int,
               lapses int, last_lapse_on date)
LANGUAGE sql STABLE AS $$
  WITH t AS (SELECT started_on FROM app.abstinence_trackers WHERE id = p_tracker_id),
       l AS (SELECT lapse_on FROM app.abstinence_lapses
             WHERE tracker_id = p_tracker_id AND voided_at IS NULL),
       b AS (                                    -- streak boundaries
         SELECT (SELECT started_on FROM t) - 1 AS d  -- the day before you started
         UNION ALL SELECT lapse_on FROM l
         UNION ALL SELECT current_date + 1          -- sentinel: tomorrow
       ),
       gaps AS (SELECT lead(d) OVER (ORDER BY d) - d - 1 AS days FROM b)
  SELECT t.started_on,
         current_date - (SELECT max(d) FROM b WHERE d <= current_date),
         (SELECT max(days) FROM gaps),
         (SELECT count(*) FROM l)::int,
         (SELECT max(lapse_on) FROM l)
  FROM t;                                   -- no tracker, or not yours: no row
$$;
```

If you started on Mar 1 with no lapses, on Mar 28 this returns `current_days = 28`. `current_date` follows the session time zone, which the API sets to the user's stored time zone per request, so the day rolls over at your midnight, not UTC's.

This is the most sensitive data in the app: it gets the same per-user isolation as everything else, and the Blob backup container must stay private.

### Study notes (phase 7)

A place to study instead of a separate note tool: topics form a tree, and each note is dated and written under any node. Details are in [spec 07](specs/07-study-notes.md).

| Table | Key columns | Purpose |
| --- | --- | --- |
| `study_topics` | id, user\_id, parent\_id (null at the root), title, status, position, archived\_at, created\_at | The tree. `UNIQUE (user_id, id)` and `FOREIGN KEY (user_id, parent_id)` to the same user's rows; titles unique among siblings, ignoring case, at the root too; a maximum depth. A topic is archived, never deleted |
| `study_notes` | id, user\_id, topic\_id, note\_date `date`, title, body (markdown), source\_label, source\_url, minutes, created\_at, updated\_at, deleted\_at, search `tsvector` | Many notes per topic and day; `note_date` defaults to today in your time zone. `FOREIGN KEY (user_id, topic_id)`; `deleted_at` is a trash; `updated_at` guards against editing a stale copy |

- **Search** is a `tsvector` over title and body with the `'simple'` configuration and `unaccent`, behind a GIN index. `unaccent` is not `IMMUTABLE`, so a generated column needs an `IMMUTABLE` wrapper (or a trigger fills the column), with a test.
- **Moving a topic** refuses to place it under its own descendant (`topic_cycle`) or deeper than the limit (`topic_too_deep`).
- **Later:** `note_links` (user\_id, from\_note\_id, to\_note\_id, label) for labeled backlinks, then a concept map.

**Rules that save pain later:** `entry_date` is a `date` in your local timezone (a journal day is not a UTC instant); timestamps are `timestamptz`; a `CHECK` trigger rejects values outside a metric's min/max; IDs are `uuid` (`gen_random_uuid()`).

### Function catalog (schema `app`)

| Area | Functions |
| --- | --- |
| Auth | `user_get_by_email`, `login_attempt_start(email)`, `session_create`, `session_get`, `session_delete`, `user_create` and `user_set_password` (CLI only) |
| Entries | `entry_create(jsonb)`, `entry_update(id, jsonb)`, `entry_delete(id)`, `entry_get(id)`, `entries_list(from, to, tag, cursor, limit)`, `entry_log(jsonb)`, `tags_list()` |
| Metrics | `metric_define(jsonb)`, `metric_update(id, jsonb)`, `metric_archive(id, archived)`, `metrics_list(include_archived)`, `entry_metrics_set(entry_id, jsonb)`, `metrics_seed` (called by `user_create`) |
| Abstinence | `tracker_create(jsonb)`, `tracker_update(id, jsonb)`, `trackers_list()`, `lapse_create(tracker_id, jsonb)`, `lapse_update(id, jsonb)`, `lapse_void(id, reason)`, `lapse_unvoid(id)`, `lapse_undo(id)`, `lapses_list(tracker_id, voided)`, `abstinence_status(tracker_id)` |
| Personal seed (CLI only) | `metric_upsert(jsonb)`, `tracker_upsert(jsonb)`, `user_set_timezone(name)` |
| KPIs | `kpi_create(jsonb)`, `kpi_update(id, jsonb)`, `kpi_delete(id)`, `kpis_list()` |
| Analytics | `metric_series(metric_id, bucket, from, to, agg)`, `metric_summary(metric_id, from, to)`, `metric_streak(metric_id, min_value)`, `kpi_status(kpi_id, at)`, `period_compare(metric_id, bucket, at, agg)` |
| Export | `export_user_data()` |
| Study notes | `study_topic_*` (create, rename, move, archive, restore, tree), `study_note_*` (save, the only content write; get, trash, restore, list), `study_search`, study log and streak: names and signatures in [spec 07](specs/07-study-notes.md) |

No function takes a user ID: each reads the tenant from `app.current_user_id()`, which the API sets per transaction (see Multi-user isolation below). Write functions take one `jsonb` payload so Python passes a dumped Pydantic model and adding a field does not change the signature.

### Example: an aggregation function

```sql
-- Weekly/monthly series with empty buckets filled, so charts have no gaps
CREATE OR REPLACE FUNCTION app.metric_series(
  p_metric_id uuid,
  p_bucket text,              -- 'day' | 'week' | 'month'
  p_from date, p_to date,
  p_agg text DEFAULT 'avg'
) RETURNS TABLE (bucket_start date, value numeric, samples int)
LANGUAGE sql STABLE AS $$
  WITH buckets AS (
    SELECT generate_series(date_trunc(p_bucket, p_from),
                           date_trunc(p_bucket, p_to),
                           ('1 ' || p_bucket)::interval)::date AS bucket_start
  ), vals AS (
    SELECT date_trunc(p_bucket, e.entry_date)::date AS bucket_start, em.value
    FROM app.entries e
    JOIN app.entry_metrics em ON em.entry_id = e.id
    WHERE em.metric_id = p_metric_id  -- RLS already limits rows to the current user
      AND e.entry_date BETWEEN p_from AND p_to
  )
  SELECT b.bucket_start,
         CASE p_agg WHEN 'sum' THEN sum(v.value) WHEN 'min' THEN min(v.value)
                    WHEN 'max' THEN max(v.value) WHEN 'count' THEN count(v.value)
                    ELSE round(avg(v.value), 2) END,
         count(v.value)::int
  FROM buckets b LEFT JOIN vals v USING (bucket_start)
  GROUP BY b.bucket_start ORDER BY b.bucket_start;
$$;
```

`metric_streak` is the classic "gaps and islands" problem (consecutive days where gym = 1), over distinct dates, since a date can have several entries: `entry_date - row_number() OVER (ORDER BY entry_date)` gives every run of consecutive days the same group key. Worth writing yourself — it is the best window-function exercise in the project.

### Example: calling it from Python

```python
from datetime import date
from uuid import UUID
from psycopg.rows import class_row
from pydantic import BaseModel

class SeriesPoint(BaseModel):          # like a TS interface, but validated at runtime
    bucket_start: date
    value: float | None                 # None = no data that week
    samples: int

async def metric_series(conn, metric_id: UUID,
                        bucket: str, start: date, end: date) -> list[SeriesPoint]:
    async with conn.cursor(row_factory=class_row(SeriesPoint)) as cur:
        await cur.execute(
            "SELECT * FROM app.metric_series(%s, %s, %s, %s)",
            (metric_id, bucket, start, end),   # tenant comes from the connection
        )
        return await cur.fetchall()     # Pyright knows this is list[SeriesPoint]
```

### Database roles (least privilege)

| Role | Can do | Used by |
| --- | --- | --- |
| `journey_owner` | Owns schema, tables, functions | Alembic only |
| `journey_api` | `EXECUTE` on `app.*` functions; no table grants | FastAPI at runtime |
| `journey_backup` (phase 6) | Read only: `pg_read_all_data` and `BYPASSRLS`, so `pg_dump` sees every user's rows under `FORCE` RLS; no writes, no `EXECUTE` | `just backup` and the nightly dump |

Functions are `SECURITY DEFINER` with `SET search_path = app, pg_temp`, so they run as the owner while the API role cannot touch tables directly. This is the real payoff of the functions-only rule: even a SQL-injection bug in the API could only call your functions, never query tables directly.

### Multi-user isolation (user = tenant)

Each user is a tenant: every tenant table carries `user_id`, and Postgres Row-Level Security enforces it, so a bug in a function or route still cannot return another user's rows. A separate `tenants` table would add nothing while one person owns one account.

|  | Before (user ID as a parameter) | After (RLS + session setting) |
| --- | --- | --- |
| Call | `app.entry_get(p_user_id, p_id)` | `app.entry_get(p_id)` |
| Who filters | Each function must remember `WHERE user_id = ...` | Postgres, on every table, in every function |
| Bug impact | A wrong or forgotten filter leaks data | Wrong filter returns nothing (fails closed) |

```sql
CREATE FUNCTION app.current_user_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('app.user_id', true), '')::uuid
$$;

ALTER TABLE app.entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.entries FORCE ROW LEVEL SECURITY;  -- applies to the owner, so SECURITY DEFINER functions obey it too
CREATE POLICY tenant_isolation ON app.entries
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
-- same three statements for every tenant table
```

```python
async def get_conn(pool: PoolDep, user: CurrentUser) -> AsyncIterator[AsyncConnection]:
    async with pool.connection() as conn, conn.transaction():
        # is_local = true: the setting dies with the transaction, so a pooled
        # connection never carries one user's identity into another request
        await conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user.id),))
        await conn.execute("SELECT set_config('TimeZone', %s, true)", (user.timezone,))
        yield conn

# Function scope commits before the response is sent; the default commits after it
DbConn = Annotated[AsyncConnection, Depends(get_conn, scope="function")]
```

**Rules:** `users`, `sessions`, `login_attempts` and `login_ip_attempts` stay outside tenant RLS, because login must count the attempt and look a user up before any tenant is known; only the auth functions, `export_user_data` (the current user's time zone) and the owner-only `user_set_timezone` touch them. `journey_owner` must not be a superuser or have `BYPASSRLS` (check `SELECT rolbypassrls FROM pg_roles` locally and on Neon). Signup stays a CLI command; a public `POST /auth/register` can be added later behind an env flag.

## Repository layout and local Docker

One monorepo, one `docker compose up`, and the whole stack runs with hot reload on both sides.

```text
journey-log/
├─ api/
│  ├─ pyproject.toml          # deps + ruff + pyright config (like package.json + tsconfig)
│  ├─ uv.lock
│  ├─ Dockerfile
│  ├─ alembic.ini
│  ├─ migrations/versions/    # 0001_schema.py, 0002_auth.py ... each runs .sql files
│  ├─ sql/
│  │  ├─ tables/              # referenced by versioned migrations
│  │  └─ functions/           # CREATE OR REPLACE, one file per function
│  ├─ backup/                 # backup image: pg_dump, restore test (phase 6)
│  ├─ seeds/local/            # personal seed data, GITIGNORED (just seed-local)
│  ├─ src/journey_api/
│  │  ├─ main.py              # FastAPI app, lifespan opens the DB pool
│  │  ├─ config.py            # pydantic-settings
│  │  ├─ db.py                # pool + get_conn dependency
│  │  ├─ auth/                # router.py, service.py, schemas.py, deps.py
│  │  ├─ entries/
│  │  ├─ metrics/
│  │  ├─ analytics/
│  │  └─ cli.py               # `journey create-user`, `set-password`, `delete-user`
│  └─ tests/
├─ web/
│  ├─ package.json, vite.config.ts, openapi-ts.config.ts
│  ├─ Dockerfile              # build stage + nginx stage
│  ├─ nginx.conf              # serves SPA, proxies /api -> api container
│  └─ src/
│     ├─ routes/              # TanStack Router file routes
│     ├─ client/              # GENERATED by hey-api, never edited
│     ├─ features/            # entries/, metrics/, dashboards/
│     └─ components/ui/
├─ infra/                     # Bicep (phase 6)
├─ .github/workflows/         # ci.yml, deploy.yml
├─ docker-compose.yml
├─ .env.example
└─ justfile                   # short commands: just up, just migrate, just gen-client
```

### Compose services

| Service | Image / build | What it does |
| --- | --- | --- |
| `db` | `postgres:17` with a healthcheck and a named volume | Local Postgres; match the major version you pick on Neon |
| `migrate` | `./api`, command `alembic upgrade head`, `depends_on: db (healthy)` | Runs once, then exits; uses the owner role |
| `api` | `./api`, `uvicorn journey_api.main:app --reload`, source mounted | Port 8000; Swagger UI at `/docs`; uses the `journey_api` role |
| `web` | `./web`, `vite dev`, source mounted | Port 5173; Vite proxies `/api` to `api:8000`, same as nginx in prod |
| `web-nginx` | `./web`, target `prod`, Compose profile `prod` | Port 8080; the built SPA behind nginx with the `/api` proxy, run locally with `api` (`just up-prod`) |

### Daily loop

1. `just up` — starts everything.
2. Change SQL in `sql/functions/` → `just migration "add streak"` → `just migrate`.
3. Change a route or Pydantic model → `just gen-client` regenerates `web/src/client` from `/openapi.json`; TypeScript errors show what the UI must update.
4. `just check` — ruff, pyright, pytest, `tsc --noEmit`, eslint. CI runs the same command.

## Roadmap

Eight phases, each ending in something you can use; you start journaling, with metrics from day one, at the end of phase 3, so later phases are shaped by actual data. Phase 7 comes after production: its notes are worth keeping only once backups and a restore test exist.

&#91;embedded content: roadmap · 7 phases, production last\] (drawn before phase 7 was added)

Every phase after 1 is a vertical slice: SQL function → migration → FastAPI route → regenerated client → UI, with tests at each layer.

| Phase | Deliverables | Done when |
| --- | --- | --- |
| 0 · Foundations | uv, Ruff, Pyright strict in VS Code; Python tutorial + FastAPI tutorial; a throwaway "hello" API | You can write a typed FastAPI route with a Pydantic model and Pyright reports zero errors |
| 1 · Local stack | Monorepo skeleton; Compose with `db`, `migrate`, `api`, `web`; Alembic baseline (schema `app`, two roles); `/health` route; Vite + Tailwind + TanStack Router shell; hey-api wired; GitHub Actions running `just check` | `docker compose up` on a clean machine gives a page that shows the API's health status |
| 2 · Auth + tenancy | `users` + `sessions` tables and functions; `create-user` and `set-password` CLI; `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`; `app.current_user_id()`; `get_conn` setting `app.user_id` and time zone; an RLS migration template and a cross-tenant pytest fixture; login page; protected route layout | Unauthenticated calls get 401, except `/api/health`; logout invalidates the session server-side; the owner role has no `BYPASSRLS`; through the nginx profile (`just up-prod`) you can log in, refresh a deep route, and log out |
| 3 · Journal + metrics | Entries, tags, `metric_definitions`, `entry_metrics`, range-check trigger, all under RLS; abstinence tracker + lapses, `abstinence_status`; seeded starter metrics; `just seed-local <email>` applying the gitignored personal seed file; CRUD routes with cursor pagination; metrics settings page; entry list (TanStack Table); entry editor (TanStack Form) with metric inputs, bodies as plain text; "quick log" form with a "log a lapse" action | You log today's entry and metrics in under a minute; the abstinence tracker shows days since your start date; a second test user gets 404 on your entry IDs |
| 4 · Analytics + KPIs | `metric_series`, `metric_summary`, `metric_streak`, `kpi_status`, `period_compare`; KPI CRUD; rendered markdown on the entry page; dashboard with Recharts charts, KPI cards, an abstinence card (days, longest streak, milestones at 7/30/90/180/365, craving trend); date range in the URL | A dashboard answers "how did I sleep this month vs last month" and "how many days am I at" with no manual work |
| 5 · Hardening | SQL function tests in pytest, each with a cross-tenant case; login rate limit per email; app theme (system, light, dark); JSON/CSV export; structured logging; error pages | `just check` covers every function; you can export all your data |
| 6 · Production | **First, backup and disaster recovery:** the `journey_backup` role (read only, `BYPASSRLS`, `pg_read_all_data`); Neon project + roles (verify `journey_owner` and `journey_api` have no `BYPASSRLS`); a nightly gpg-encrypted plain-SQL `pg_dump` to private Blob storage (Bicep, immutable for 7 days), restore-tested every night; `just backup`; `just restore-test`, which restores into a throwaway container and checks every tenant table, the study tables of phase 7 included; `just release-migrate` (backup, then `alembic upgrade head`); `docs/RECOVERY.md`. Then: Bicep for the Container Apps environment and two apps; GHCR images; deploy workflow that runs `just release-migrate`, never `alembic` directly; login rate limit per IP, behind the trusted client IP of Azure's ingress | A restore from last night's dump passes `just restore-test`; pushing to `main` backs up, migrates and deploys; the app works from your phone over HTTPS |
| 7 · Study notes | Topic tree (`study_topics`, move with cycle and depth checks, archive and restore, sidebar tree, `/study/$topicId`); notes in a topic as plain text, with subtopics included, a stale-copy check (409 `stale_note`), local draft recovery and a trash; backup and restore coverage of the new tables; markdown rendering with math; full-text search with snippets and topic paths; study log, weekly minutes and a learning-day streak on the dashboard; Markdown export as a zip and `just export-notes <email> <dir>`. Each table is in `export_user_data()` from the slice that adds it | You study from the app alone: find any note by a word, accents ignored; a deleted note comes back from the trash; last night's dump restores every note; the Markdown export opens in any editor |

## Python for a TypeScript / C# developer

Most of what you need maps one-to-one to things you already use daily; learn these concepts in phase 0 and pick up the rest while building.

| You know (TS / C#) | Python equivalent | Note |
| --- | --- | --- |
| `package.json` / `.csproj` | `pyproject.toml` | Deps, scripts, tool config in one file |
| `npm install` / `dotnet add package` | `uv add fastapi` | `uv sync` = `npm ci` |
| `npx` / `dotnet tool run` | `uv run` / `uvx` | `uv run pytest` runs inside the project venv |
| `node_modules` | `.venv/` | Per-project, never committed |
| `tsc --strict` | `pyright` with `typeCheckingMode = "strict"` | Only checks; never runs code |
| `interface User { id: string }` | `class User(BaseModel): id: UUID` | Pydantic also validates at runtime, like zod |
| `string \| null` / `string?` | `str \| None` | `None` is `null` |
| `async/await`, `Promise<T>` / `Task<T>` | `async def` / `await`, `Coroutine` | Same mental model; one event loop |
| ASP.NET DI `[FromServices]` | FastAPI `Depends(get_conn)` | Dependencies are plain functions |
| `using` / `try...finally` | `async with pool.connection() as conn:` | Context managers close resources |
| Express middleware / ASP.NET filters | FastAPI dependencies + middleware | Auth = a `current_user` dependency |
| LINQ `.Select().Where()` | list comprehensions `[x.id for x in xs if x.ok]` | Read them right to left |
| `export` / `namespace` | modules = files, packages = folders | `from journey_api.db import get_conn` |
| Jest / xUnit | pytest | Plain `assert`, fixtures instead of setup methods |
| `enum` | `class Bucket(StrEnum)` | Serialises to its string value |

### Before / after: one endpoint

**Express + zod (what you know):**

```ts
const EntryIn = z.object({ entryDate: z.string().date(), title: z.string().max(200) });
app.post("/entries", requireAuth, async (req, res) => {
  const body = EntryIn.parse(req.body);
  const { rows } = await pool.query("SELECT * FROM app.entry_create($1, $2)", [req.user.id, body]);
  res.status(201).json(rows[0]);
});
```

**FastAPI + Pydantic (what you will write):**

```python
class EntryIn(BaseModel):
    entry_date: date
    title: str = Field(max_length=200)

@router.post("/entries", status_code=201)
async def create_entry(body: EntryIn,
                       user: CurrentUser,          # auth dependency
                       conn: DbConn) -> EntryOut:  # return type = response schema + OpenAPI
    return await entries_service.create(conn, user.id, body)
```

Validation, the 422 error response and the OpenAPI schema all come from the type hints; nothing is registered by hand.

### Learning path (phase 0)

- [ ] Official Python tutorial, chapters 3–9 (syntax, data structures, modules, classes)
- [ ] Typing: `list[int]`, `dict[str, X]`, unions, `Optional`, generics, `Protocol` (= TS structural interface)
- [ ] FastAPI official tutorial, "First steps" through "Dependencies" and "Security"
- [ ] Pydantic v2 "Models" and "Fields" pages
- [ ] psycopg 3 "Basic module usage" + "Row factories" + "Connection pools"

## Claude Code setup

For Claude Code to carry the whole project, it needs four things: rules it reads every session, a spec for each task, checks it can run itself, and guardrails it cannot skip. Phase 0 stays yours: the agent can write the Python, but you need enough to review it.

### What goes in the repo

| File | Holds | Why |
| --- | --- | --- |
| `AGENTS.md` + `CLAUDE.md` | Commands, architecture rules, gotchas. `CLAUDE.md` is one line: `@AGENTS.md`, so Codex CLI reads the same rules | Loaded every session; keep it short, or rules get ignored |
| `api/CLAUDE.md`, `web/CLAUDE.md` | Python-only and React-only conventions | Loaded only when the agent works in that folder |
| `docs/PLAN.md` | This doc exported to Markdown | The source of truth the agent plans against |
| `docs/specs/NN-<slice>.md` | One per vertical slice: files, function signatures, endpoints, out of scope, how to verify | A precise spec beats watching the implementation |
| GitHub Issues | One issue per spec, labelled by phase | Claude drives them with the `gh` CLI |
| `.claude/settings.json` | Permissions + hooks | Deterministic rules, not advice |
| `.claude/agents/*.md` | Reviewer subagents | Fresh context to check the work |
| `.claude/skills/*/SKILL.md` | Repeatable workflows | Loaded on demand, not every session |
| `.github/workflows/ci.yml` | `just check` on every PR | The final gate, outside the agent |

### CLAUDE.md / AGENTS.md skeleton

```markdown
# Journey Log
Python 3.13 API (FastAPI, psycopg 3, Pydantic), Postgres 17, React + TanStack. Plan: @docs/PLAN.md

## Commands
- just up | just migrate | just migration "<name>" | just gen-client | just check
- Single test: cd api && uv run pytest tests/path::test_name

## Rules
- IMPORTANT: all data access goes through app.* SQL functions. No SQL against tables from Python.
- Every tenant table: ENABLE + FORCE RLS + tenant_isolation policy + cross-tenant test.
- Functions never take a user id; use app.current_user_id().
- Migrations are append-only. Never edit one that is merged.
- web/src/client/ is generated. Never edit it; run just gen-client.
- Pyright strict must pass. No `# type: ignore` without a comment saying why.

## Workflow
- Work one GitHub issue at a time, on a branch named phase-N/<slice>.
- Done = just check passes and the tenant-reviewer subagent reports no gaps.
```

### Guardrails: permissions and hooks

| Kind | Rule | Effect |
| --- | --- | --- |
| Allow | `Bash(just *)`, `Bash(uv run *)`, `Bash(docker compose *)`, `Bash(git *)`, `Bash(gh *)`, `Bash(pnpm *)` | Routine work runs without prompts |
| Deny | Read `.env*`; `Bash(git push --force*)`; `Bash(docker compose down -v*)` | Secrets and data stay safe |
| Hook · PostToolUse `Edit\|Write` | `ruff format` + `ruff check --fix` on `.py`; `prettier` on `.ts/.tsx` | Every edit lands formatted |
| Hook · PreToolUse `Edit\|Write` | Script exits 2 for `web/src/client/**` or a merged migration | Blocks the edit before it happens |
| Hook · Stop | Runs `just check`; blocks the turn from ending while it fails | The agent cannot declare "done" on red tests |

Add one SQL test that makes the RLS rule enforceable: it lists tables in schema `app` where `relrowsecurity` or `relforcerowsecurity` is false (excluding `users`, `sessions`, `login_attempts`, `login_ip_attempts`) and fails if any exist. A forgotten policy then breaks `just check`, so the Stop hook catches it.

### Subagents

| Name | Tools | Checks |
| --- | --- | --- |
| `tenant-reviewer` | Read, Grep, Glob, Bash | Diff against the spec: RLS on new tables, no user\_id parameters, no raw table SQL in Python, cross-tenant test present |
| `sql-reviewer` | Read, Grep, Glob | Function correctness, indexes for new filters, `STABLE`/`VOLATILE` set right, empty-bucket handling |
| `test-writer` | Read, Edit, Write, Bash | Writes failing tests from the spec before implementation |

### Skills

- **`new-slice`** (manual, `/new-slice 12`): read issue 12 and its spec → SQL function → migration → pytest for the function → FastAPI route + Pydantic models → `just gen-client` → UI → `just check` → tenant-reviewer → PR.
- **`new-sql-function`**: file layout in `sql/functions/`, `SECURITY DEFINER` + `search_path`, how to re-apply it in a migration, test template.
- **`explain-python`** (for you): when you ask "why", explain the Python in terms of the TS/C# table above.

### The per-task loop

1. Open a fresh session (`/clear`) and name the issue.
2. Plan mode: the agent reads the spec and the files it touches, then writes a plan. You review it, the main learning moment.
3. Implement the slice. Hooks format each edit; the Stop hook holds the turn until `just check` is green.
4. `tenant-reviewer` checks the diff in a fresh context; the agent fixes the gaps it reports.
5. Commit, open the PR, CI runs `just check` again. You merge.

### First prompts to run

- *"Read docs/PLAN.md. Interview me about phase 1 with AskUserQuestion, then write docs/specs/01-local-stack.md and one GitHub issue per slice."*

Sources: [Claude Code best practices](https://code.claude.com/docs/en/best-practices.md), [Hooks guide](https://code.claude.com/docs/en/hooks-guide.md), [Subagents](https://code.claude.com/docs/en/sub-agents.md), [Memory / CLAUDE.md](https://code.claude.com/docs/en/memory.md), [Skills](https://code.claude.com/docs/en/skills.md)

## Production

Decided: Neon, not Supabase, because you only need Postgres, and Neon's free plan sleeps and wakes on its own, while Supabase's pauses until you resume it by hand.

### Neon vs Supabase for this app

|  | Neon Free | Supabase Free |
| --- | --- | --- |
| Storage per project | 1 GB | 500 MB |
| Compute | 100 CU-hours per project per month, autoscale up to 2 CU | Shared nano instance |
| When idle | Scales to zero after 5 min; next query wakes it in a few hundred ms | Paused after 7 days of low activity; you click "Resume" in the dashboard |
| What you would use | Postgres + branching | Postgres only — its Auth, REST (PostgREST) and Storage duplicate your own API |
| Extra win | A database branch per pull request to test migrations | — |

A journal you might not open for a week is exactly the case where Supabase's pause bites. Supabase only becomes the better pick if you later drop the Python API and let PostgREST expose your functions directly.

**Neon setup notes:** use the **pooled** connection string (`-pooler` host) for the API with psycopg `prepare_threshold=None`; use the **direct** string for Alembic. Create the `journey_owner` and `journey_api` roles exactly as locally.

### Azure Container Apps

| Piece | Setting |
| --- | --- |
| Environment | One Consumption-plan environment |
| `web` app | nginx image; **external** ingress; serves the SPA and proxies `/api` to the API |
| `api` app | FastAPI image; **internal** ingress only — not reachable from the internet |
| Scale | min replicas 0, max 1 for both (personal use) |
| Secrets | `DATABASE_URL`, session secret as Container Apps secrets (Key Vault later if wanted) |
| Images | `ghcr.io/<you>/journey-api`, `journey-web`, tagged by git SHA |
| Deploy | GitHub Actions: `just check` → build/push images → run `alembic upgrade head` (as an ACA job or a workflow step) → update both apps |

The Consumption plan's monthly free grant per subscription is 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million requests; a scale-to-zero personal app should stay inside it.

### Risks and open questions

- **Cold starts stack.** After idle time, the first request waits for the container to start and Neon to wake. Acceptable for a journal; if not, set the `api` app to min replicas 1 (costs money).
- **Backups.** The first slice of phase 6, before any real data reaches production ([spec 06](specs/06-production.md)): a nightly gpg-encrypted plain-SQL `pg_dump` by `journey_backup` to private Blob storage (kept 8 days nightly, 35 weekly, 400 monthly), restore-tested every night by `just restore-test`; `just release-migrate` backs up before every production migration and stops if the backup fails. The JSON/CSV export of phase 5 is a second, portable copy, not a way back: nothing imports it.
- **Backups of study notes (phase 7).** The nightly dump covers the study tables once `journey_backup` can read them, and the restore test checks them. The trash keeps a deleted note for 30 days, which covers a mistake made between two dumps. The JSON and Markdown exports are the portable copy, pulled monthly. Changing any of these numbers needs your approval.
- **Check on Neon before phase 6:** a role with `BYPASSRLS` and `pg_read_all_data` can be created for `journey_backup`, and the `unaccent` extension is available for phase 7's search.
- **Login hardening.** Rate-limit `/auth/login` (phase 5: count failures per email in a table, lock for 15 min after 5; phase 6: 20 per client address in 15 min, from the entry Azure's ingress appends to `X-Forwarded-For`) and set cookies `HttpOnly; Secure; SameSite=Lax`.
- **Decided:** day one starts with the seeded starter metrics (Data model section); adjust after the first weeks of real use.
- **Decided:** the default `*.azurecontainerapps.io` URL, no custom domain (spec 06).

### Sources

- [Neon Free plan limits](https://neon.com/faqs/free-plan-limits-and-quotas), [Neon scale to zero](https://neon.com/faqs/best-managed-postgres-databases-pay-per-use), [Neon vs Supabase free plans](https://neon.com/guides/neon-vs-supabase-free-plan)
- [Supabase project pausing](https://supabase.com/docs/guides/platform/free-project-pausing)
- [Azure Container Apps billing](https://learn.microsoft.com/azure/container-apps/billing)
- [FastAPI: generating clients (Hey API)](https://fastapi.tiangolo.com/advanced/generate-clients/)
- [psycopg 3 features](https://psycopg.org/features), [pwdlib](https://frankie567.github.io/pwdlib), [fastapi-users maintenance note](https://pypi.org/project/fastapi-users/15.0.0/)
- [ty beta status](https://github.com/astral-sh/ty/), [alembic\_utils](https://olirice.github.io/alembic_utils)
