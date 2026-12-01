# Spec 04: Analytics and KPIs

Phase 4 of [PLAN.md](../PLAN.md). Written 2026-11-30; every question and decision is in the [decision log](#decision-log).

## Goal

A dashboard answers "how did I sleep this month vs last month", "how am I doing against my goals" and "how many days am I at" with no manual work, and entry bodies render as formatted markdown.

## Out of scope

- Saved dashboard layouts (`dashboards`, `dashboard_widgets` — moved to Later in PLAN.md). The dashboard renders from a typed widget list in code with the same config shape, so saved layouts can slot in later without rewriting widgets.
- Login rate limit, JSON/CSV export, structured logging, error pages (phase 5).
- Neon, Azure Container Apps, Bicep, deploy workflow, Blob backups (phase 6).
- Custom week start days (weeks are ISO Monday–Sunday via Postgres `date_trunc('week', …)`).
- Historical KPI attainment trends (only point-in-time `kpi_status(kpi_id, at)`).

## Design

### Tables and schema changes

All new tables are tenant tables made from `api/sql/templates/tenant_table.sql`: `user_id`, `ENABLE` and `FORCE` RLS, policy `tenant_isolation`, composite foreign keys `(user_id, …)`.

| Table | Change | Migration |
| --- | --- | --- |
| `kpis` | New table: `id`, `user_id`, `metric_id`, `name` (default empty), `period` (`day`/`week`/`month`), `agg` (`sum`/`avg`/`min`/`max`/`count`), `target numeric` (not NaN/Infinity), `direction` (`higher_is_better`/`lower_is_better`); composite FK `(user_id, metric_id) REFERENCES app.metric_definitions (user_id, id)`; index `(user_id, metric_id)` | `0008` |
| `metric_definitions` | Add `show_on_dashboard boolean NOT NULL DEFAULT true` | `0008` |
| `abstinence_trackers` | Add `craving_metric_id uuid`; composite FK `(user_id, craving_metric_id) REFERENCES app.metric_definitions (user_id, id)`; partial index `(user_id, craving_metric_id) WHERE craving_metric_id IS NOT NULL` | `0008` |

- KPIs have no child rows and are hard-deleted with `kpi_delete`.
- Archiving a metric does not delete its KPIs or unlink it from a tracker; `kpi_create` rejects an archived metric (`metric_archived`), while `kpi_status` continues to evaluate existing KPIs on archived metrics.
- `craving_metric_id` may be null (unpaired). When set, it must reference an existing metric owned by the current user (otherwise `unknown_metric`).

### Rules that are easy to break

- **Changing `RETURNS TABLE` on functions applied by merged migrations.** Adding `show_on_dashboard` and `craving_metric_id` changes the return columns of `metrics_list`, `metric_define`, `metric_update`, `metric_archive`, `trackers_list`, `tracker_create` and `tracker_update`. Merged migrations `0004` and `0006` execute those files during a rebuild from zero, before `0008` adds the columns. To keep one file per function and make both a clean rebuild and a `0007 → 0008` upgrade succeed:
  - `metrics_list.sql`, `metric_archive.sql` and `trackers_list.sql` switch from `LANGUAGE sql` to `LANGUAGE plpgsql`, so column references are resolved at runtime rather than at `CREATE FUNCTION` time (the other four are already PL/pgSQL).
  - Each changed function file starts with `DROP FUNCTION IF EXISTS …;` before `CREATE FUNCTION`, because `CREATE OR REPLACE FUNCTION` cannot change an existing `RETURNS TABLE` column list on an existing database.
  - Migration `0008` adds the columns first, then re-applies the changed function files.
  - Slice `02` tests both a rebuild from zero and an upgrade from `0007` to `0008` with existing rows.
- **`seed-local` upsert order.** `api/src/journey_api/seed_local.py` must upsert `metrics` before `abstinence_trackers` so `craving_metric_key` can reference a metric defined in the same seed file.
- **Session time zone.** `current_date` and `date_trunc` in `metric_streak`, `kpi_status` and `period_compare` use the user's stored time zone set by `get_conn`.
- **Bounded ranges.** `metric_series` rejects `p_from > p_to` and spans longer than 5 years (`1827` days) with `JL422` `invalid_range`, preventing runaway `generate_series` calls.
- **`numeric` rejects NaN and infinity** in both the `kpis.target` check constraint and Pydantic `Number`.

### Errors

Expected errors continue to use `JL409` and `JL422` with a code as the message. Unknown or foreign IDs in path parameters return no row (or false) and become `404`; unknown or foreign `metric_id` in request bodies raises `JL422` `unknown_metric`.

| SQLSTATE | New codes |
| --- | --- |
| `JL422` | `invalid_kpi` (bad period, agg, direction or non-finite target), `invalid_range` (`from > to` or span > 5 years), `invalid_bucket` (unsupported bucket for the function), `invalid_agg` (unsupported `agg` of `metric_series` or `period_compare`), `unknown_metric` (also for `craving_metric_id` / `craving_metric_key` and `kpi_create`), `metric_archived` (on `kpi_create`) |

### Functions

All are `SECURITY DEFINER SET search_path = app, pg_temp`, take no user id, and are granted to `journey_api` unless marked **owner**. Reads are `STABLE`, writes `VOLATILE`.

| Function | Migration | Does |
| --- | --- | --- |
| `kpi_create(jsonb)` | `0008` | Creates a KPI (`metric_id`, optional `name`, `period`, `agg`, `target`, `direction`); raises `unknown_metric`, `metric_archived`, `invalid_kpi` |
| `kpi_update(id, jsonb)` | `0008` | Updates `name`, `period`, `agg`, `target`, `direction` (not `metric_id`); returns no row if unknown/foreign |
| `kpi_delete(id)` | `0008` | Deletes a KPI; returns boolean |
| `kpis_list()` | `0008` | Lists the current user's KPIs ordered by metric name, period, id |
| `metric_define`, `metric_update`, `metric_archive`, `metrics_list`, `metric_upsert` (**owner**) | `0008` | Include `show_on_dashboard` (defaults to `true` on create/upsert when omitted) |
| `tracker_create`, `tracker_update`, `trackers_list`, `tracker_upsert` (**owner**) | `0008` | Include `craving_metric_id`; `tracker_create`/`tracker_update` validate `craving_metric_id` (`unknown_metric`); `tracker_upsert` accepts optional `craving_metric_key` and resolves it by key (`unknown_metric` if missing) |
| `metric_series(metric_id, bucket, from, to, agg DEFAULT NULL)` | `0009` | Returns `TABLE (bucket_start date, value numeric, samples int)`. `bucket` in `('day', 'week', 'month')`. Uses the metric's `default_agg` when `agg` is null. Fills empty buckets with `value = NULL, samples = 0`. Returns no rows if the metric does not exist or belongs to another user (route checks metric existence or returns 404). Rounds `avg` to 2 decimal places |
| `metric_summary(metric_id, from, to)` | `0009` | Returns `TABLE (samples int, total numeric, avg numeric, min numeric, max numeric, latest_date date, latest_value numeric)` over `[from, to]`. One row per existing metric (null stats and `samples = 0` when no values exist in range); no row if metric is unknown/foreign |
| `metric_streak(metric_id, min_value DEFAULT NULL)` | `0009` | Returns `TABLE (current_days int, longest_days int, last_day date)`. Qualifying day: when `min_value IS NOT NULL`, `value >= min_value`; otherwise `boolean` → `value = 1`, `duration` → `value > 0`, `number`/`integer`/`scale` → any logged value. Gaps-and-islands via `entry_date - row_number() OVER (ORDER BY entry_date)`. `current_days` is the run ending on `current_date` or `current_date - 1`, else `0`. No row if metric is unknown/foreign |
| `kpi_status(kpi_id, at DEFAULT NULL)` | `0009` | Returns `TABLE (kpi_id uuid, metric_id uuid, period text, period_start date, period_end date, agg text, value numeric, samples int, target numeric, direction text, met boolean, progress numeric)`. `at` defaults to `current_date`. Computes the KPI's aggregation over `[period_start, period_end]` containing `at`. `met` is `NULL` when `samples = 0`, otherwise `value >= target` (`higher_is_better`) or `value <= target` (`lower_is_better`). `progress` is `NULL` when `samples = 0` or `target = 0`, else `round(value / target, 4)` (`higher_is_better`) or `round(target / value, 4)` when `value > 0` (`lower_is_better`, `NULL` if `value <= 0`). No row if KPI is unknown/foreign |
| `period_compare(metric_id, bucket, at DEFAULT NULL, agg DEFAULT NULL)` | `0009` | Returns `TABLE (current_start date, current_end date, current_value numeric, current_samples int, previous_start date, previous_end date, previous_value numeric, previous_samples int, delta numeric, pct_change numeric)`. `bucket` in `('week', 'month')`, `at` defaults to `current_date`, `agg` defaults to the metric's `default_agg`. Compares the period containing `at` against the immediately preceding period. `delta = current_value - previous_value`; `pct_change = round((current_value - previous_value) / abs(previous_value) * 100, 2)` when `previous_value` is non-null and non-zero, else `NULL`. No row if metric is unknown/foreign |

**404 vs empty series.** Because `metric_series` returns a set of buckets, an unknown metric produces 0 rows just like an impossible empty range would. The function validates `p_from <= p_to` first and joins against `app.metric_definitions WHERE id = p_metric_id`; since a valid range always has at least one bucket, 0 rows unambiguously means the metric does not exist (or belongs to another user), so the API answers `404`.

### API

All routes live under authenticated routers (`Depends(current_user)`), so the existing 401 test covers every new route automatically.

| Route | Success | Failure |
| --- | --- | --- |
| `GET /api/kpis`, `POST /api/kpis` | 200, 201 | 422 (`unknown_metric`, `metric_archived`, `invalid_kpi`) |
| `PATCH /api/kpis/{id}`, `DELETE /api/kpis/{id}` | 200, 204 | 404, 422 |
| `GET /api/kpis/{id}/status?at=YYYY-MM-DD` | 200 | 404, 422 |
| `GET /api/metrics/{id}/series?bucket=week&from=…&to=…&agg=…` | 200 | 404, 422 (`invalid_range`) |
| `GET /api/metrics/{id}/summary?from=…&to=…` | 200 | 404, 422 (`invalid_range`) |
| `GET /api/metrics/{id}/streak?min_value=…` | 200 | 404, 422 |
| `GET /api/metrics/{id}/compare?bucket=month&at=…&agg=…` | 200 | 404, 422 |

Updated payloads on existing routes:
- `GET /api/metrics`, `POST /api/metrics`, `PATCH /api/metrics/{id}`, `PUT /api/metrics/{id}/archived` include `show_on_dashboard: bool` (optional on create/patch, default `true` on create).
- `GET /api/abstinence/trackers`, `POST /api/abstinence/trackers`, `PATCH /api/abstinence/trackers/{id}` include `craving_metric_id: UUID | None` (optional on create/patch; explicit `null` on patch clears the link).

### Personal seed data

`api/seeds/personal.example.toml` adds optional fields:
- Under `[[abstinence_trackers]]`: `craving_metric_key = "caffeine_craving"` (optional string; resolved by key after metrics are upserted).
- Under `[[metrics]]`: `show_on_dashboard = true` (optional boolean).

Error reporting keeps the phase 3 rule: errors name the place in the file (`abstinence_trackers #1`), never a value from it.

### Web

- **New dependencies:**
  - Slice `01`: `react-markdown`, `remark-gfm`, `remark-breaks` (never `rehype-raw`); `vitest`, `jsdom`, `@testing-library/react` (wired into `just check`).
  - Slice `06`: `recharts`.
- **Entry page (`/entries/$id`):** Read view rendering markdown (GFM tables, task lists, links, code blocks; raw HTML disabled so `<script>` renders as text), with an Edit button toggling to the existing editor.
- **Navigation (`_authed.tsx`):** Add `Dashboard` (`/dashboard`) and `KPIs` (`/settings/kpis`, or under Settings alongside Metrics).
- **Settings & trackers:**
  - `/settings/metrics`: toggle `show_on_dashboard` per metric.
  - `/settings/kpis`: list, create, edit and delete KPIs (metric selector, optional name, period, aggregation, target, direction).
  - `/trackers` & `/trackers/$id`: optional craving metric selector (lists active metrics, with "None" option to clear).
- **Dashboard (`/dashboard`):**
  - Typed search params in the URL: `from`, `to` (default last 30 days in the user's time zone), `bucket` (`day` | `week` | `month`, default `week`). Range presets (e.g. 14d, 30d, 90d, 1y) and bucket switcher update the URL and survive a refresh.
  - Rendered from a typed `DashboardWidget` discriminated union in code (`kpi_card` | `abstinence_card` | `metric_chart`) whose config shape matches a future `dashboard_widgets.config` column:
    - **KPI cards** (generated from `kpis_list`): current value vs target, met / not-met / no-data state, period dates, progress indicator.
    - **Abstinence cards** (generated from active trackers): current days, longest streak, lapse count, milestones at **7 / 30 / 90 / 180 / 365** days (achieved badges + progress to next milestone), and a Recharts craving trend chart over `[from, to]` when `craving_metric_id` is set.
    - **Metric cards** (generated from active metrics where `show_on_dashboard = true`): Recharts line/bar chart from `metric_series`, summary strip (avg/total/min/max/samples from `metric_summary`), streak badge from `metric_streak`, and period comparison ("This month vs last month" / "This week vs last week" with delta & % change from `period_compare`).

## Slices

One GitHub issue, one branch and one PR each, in order. Each depends on the one before.

### 01 · Render entry markdown

**Branch** `phase-4/01-entry-markdown` · **Depends on** phase 3 (`#34`) · **Issue** `#37`

- Add `react-markdown`, `remark-gfm` and `remark-breaks` (no `rehype-raw`).
- Add a read view to `/entries/$id` with an Edit toggle; keep `/entries/new` opening directly in edit mode.
- Add Vitest with a DOM environment (`jsdom` + `@testing-library/react`) to `web/` and run it in `just _check-web` (so `just check` and CI run web tests on every PR).

**Verify**

- Vitest: `<script>alert(1)</script>` in an entry body renders as literal text, with no `<script>` element in the DOM.
- Vitest: GFM tables and task lists render as HTML table and checkbox elements.
- `rehype-raw` is not in `web/package.json` or `web/pnpm-lock.yaml`.
- By hand: `/entries/$id` opens in formatted read view and toggles cleanly to edit and back.

### 02 · KPIs, dashboard flags and tracker craving link

**Branch** `phase-4/02-kpis-schema` · **Depends on** 01

- Migration `0008`: `app.kpis` table (with RLS + `FORCE RLS` + `tenant_isolation` + composite FK), `metric_definitions.show_on_dashboard`, `abstinence_trackers.craving_metric_id` (with composite FK), KPI CRUD functions (`kpi_create`, `kpi_update`, `kpi_delete`, `kpis_list`), updated metric and tracker functions (`DROP FUNCTION IF EXISTS` + PL/pgSQL for `metrics_list`/`metric_archive`/`trackers_list`), and `seed-local` support for `craving_metric_key` (upserting metrics before trackers) and `show_on_dashboard`.

**Verify** (pytest, against the real database)

- Catalog tests pass: `kpis` has RLS, `FORCE RLS`, `tenant_isolation`, composite FK, and `journey_api` execute grants match the allowlist.
- Schema rebuilds from zero (`0001 → 0008`), AND upgrading an existing database from `0007 → 0008` preserves existing metrics and trackers (defaulting `show_on_dashboard = true`, `craving_metric_id = NULL`).
- `kpi_create` rejects unknown/foreign metrics (`unknown_metric`), archived metrics (`metric_archived`), invalid period/agg/direction and NaN/Infinity targets (`invalid_kpi`).
- `kpi_update` updates fields without changing `metric_id`; `kpi_delete` removes the row.
- `tracker_create`/`tracker_update` accept a valid own metric, reject a foreign/unknown metric (`unknown_metric`), and allow clearing `craving_metric_id` to null.
- `seed-local` upserts metrics before trackers, links `craving_metric_key`, rejects an unknown key without printing any value from the file, and is idempotent on rerun.
- Cross-tenant: another user cannot list, update, delete or reference your KPIs, metrics or trackers.

### 03 · Analytics SQL functions

**Branch** `phase-4/03-analytics-functions` · **Depends on** 02

- Migration `0009`: `metric_series`, `metric_summary`, `metric_streak`, `kpi_status`, `period_compare`.

**Verify** (pytest, against the real database)

- `metric_series`: day, week (ISO Monday start) and month buckets fill empty buckets with `value = NULL, samples = 0`; default aggregation used when `agg` is null; explicit `sum`/`avg`/`min`/`max`/`count` respected; `from > to`, spans > 5 years, and invalid bucket raise `JL422`; unknown/foreign metric returns 0 rows.
- `metric_summary`: computes `samples`, `total`, `avg`, `min`, `max`, `latest_date`, `latest_value` within `[from, to]`; empty range returns 1 row with `samples = 0` and nulls; unknown/foreign metric returns 0 rows.
- `metric_streak`: kind-aware defaults (`boolean`: `value = 1`; `duration`: `value > 0`; `scale`/`number`/`integer`: any logged value) and explicit `min_value`; gaps-and-islands computes `longest_days` across multiple runs; `current_days` stays active if the latest qualifying day is today or yesterday in the user's time zone and drops to 0 after a full missed day; unknown/foreign metric returns 0 rows.
- `kpi_status`: evaluates `day`/`week`/`month` around `at` (default `current_date` in user's time zone) for both `higher_is_better` and `lower_is_better`; `met` and `progress` are null when `samples = 0`; unknown/foreign KPI returns 0 rows.
- `period_compare`: compares current vs previous `week` and `month` around `at`; computes `delta` and `pct_change` (null when previous is null or 0); unknown/foreign metric returns 0 rows.
- Cross-tenant: for every analytics function, calling with another user's metric or KPI ID returns 0 rows and never includes another user's entry values.

### 04 · KPIs and analytics API

**Branch** `phase-4/04-analytics-api` · **Depends on** 03

- FastAPI packages (`kpis/` and `analytics/`, or combined `analytics/`) with strict Pyright Pydantic schemas, route handlers, error mapping, updated `metrics/` and `abstinence/` schemas for `show_on_dashboard` and `craving_metric_id`, and regenerated client (`just gen-client`).

**Verify** (pytest)

- Every new route answers `401` without a session cookie.
- A second user gets `404` on every KPI and analytics route with the first user's IDs, with the same body as an unknown ID.
- Body `metric_id` / `craving_metric_id` belonging to another user answers `422` `unknown_metric`, identical to an unknown ID.
- Invalid ranges (`from > to`, > 5 years), invalid buckets, NaN/Infinity targets and archived metrics on KPI creation answer `422`.
- `just check` passes (ruff, pyright strict, pytest, client drift check, web checks).

### 05 · KPIs and settings UI

**Branch** `phase-4/05-kpis-settings-ui` · **Depends on** 04

- `/settings/kpis` route with TanStack Form for creating, editing and deleting KPIs.
- `show_on_dashboard` toggle on `/settings/metrics`.
- Craving metric selector on `/trackers` and `/trackers/$id`.
- Navigation link in `_authed.tsx`.

**Verify** (by hand in a browser + `just check`)

- Create, edit and delete a KPI; invalid targets show a clear error.
- Toggle `show_on_dashboard` on a metric and reload; the setting persists.
- Pair a tracker with a craving metric, reload, and clear the pairing.

### 06 · Dashboard UI

**Branch** `phase-4/06-dashboard-ui` · **Depends on** 05

- Install `recharts`.
- Add `/dashboard` route (linked in `_authed.tsx`) with typed URL search params (`from`, `to`, `bucket`) and range presets.
- Build the dashboard from a typed `DashboardWidget` list (`kpi_card`, `abstinence_card`, `metric_chart`) whose config shape matches a future `dashboard_widgets.config`.
- Implement KPI cards, abstinence cards (current days, longest streak, 7/30/90/180/365 milestones, craving trend Recharts chart when paired), and metric chart cards (Recharts series, summary strip, streak badge, period comparison).
- Add Vitest unit tests for milestone calculation and dashboard widget list builder.

**Verify** (Vitest + by hand in a browser)

- Vitest: milestone helper computes achieved milestones and next milestone progress across edge cases (0, 6, 7, 30, 365, 400 days); widget list builder outputs the expected typed configs from KPIs, trackers and `show_on_dashboard` metrics.
- By hand: date range and bucket live in the URL and survive a refresh.
- By hand: dashboard shows sleep/metric trends, "this month vs last month" comparison, KPI met/unmet status, and abstinence card with days, milestones and craving trend.

### 07 · Acceptance through nginx

**Branch** `phase-4/07-acceptance` · **Depends on** 06

- Extend `.github/scripts/acceptance.sh` to create a KPI, read `kpi_status`, `metric_series`, `metric_summary`, `metric_streak` and `period_compare`, and verify the second user gets `404` on both the KPI ID and the first user's metric analytics routes.

**Verify**

- `acceptance` is green on the PR.
- By hand through `just up-prod`: log in, view rendered markdown on an entry, and use `/dashboard` to inspect metric trends, period comparisons, KPIs and abstinence cards.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | Phase 4 has no spec yet (only open issue `#37`); how to proceed? | Spec and GitHub issues only on `phase-4/spec` (recommended); spec, issues and slice 01; slice 01 without a spec | **Spec and issues only** | Slice `04-01` starts after `phase-4/spec` is merged |
| 2 | Single dashboard vs saved `dashboards` / `dashboard_widgets`? | Single built-in dashboard (recommended); saved dashboards and widgets | **Single dashboard from a typed widget list in code** (same config shape a future `dashboard_widgets.config` would use); KPI cards from `kpis`, abstinence cards from active trackers, metric charts controlled by `metric_definitions.show_on_dashboard`; move `dashboards`/`dashboard_widgets` to Later in `PLAN.md` | Avoids premature layout CRUD while keeping the UI architecture ready for saved layouts later |
| 3 | How is an abstinence tracker paired with its craving metric? | Nullable `craving_metric_id` FK on `abstinence_trackers` (recommended); UI-only selection | **`craving_metric_id` FK on `abstinence_trackers`** (editable in tracker UI and optional `craving_metric_key` in `seed-local`) | Pairing is persisted per tracker, tenant-isolated via composite FK, and seedable |
| 4 | How does `metric_streak` define a qualifying day across metric kinds? | Kind-aware default with optional `min_value` threshold (recommended); any logged value for non-boolean; boolean only | **Kind-aware default** (`boolean`: `value = 1`; `duration`: `value > 0`; others: any logged value) with optional `min_value` threshold | Works sensibly out of the box for every starter metric and supports custom thresholds |

The user approved the plan this spec is written from.

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| Reuse `#37` as slice `04-01` | Putting entry markdown + Vitest first makes the web test runner available to every subsequent Phase 4 UI slice |
| Switch `metrics_list.sql`, `metric_archive.sql` and `trackers_list.sql` to PL/pgSQL with `DROP FUNCTION IF EXISTS` | Keeps one file per function while allowing both a clean rebuild from zero and an in-place `0007 → 0008` upgrade |
| Line breaks in entry bodies are kept (`remark-breaks`; added after slice 02) | Plain markdown joins lines, which changed how entries written before it look |
| Images in entry bodies are not loaded; their alt text shows (added after slice 02) | Not needed for now, and the server of an image would learn when an entry is read |
| `seed-local` upserts metrics before trackers | Allows `craving_metric_key` to reference a craving metric defined in the same `personal.toml` |
| `metric_streak` counts today or yesterday as an active streak | Prevents a streak from appearing broken at `0` every morning before the user logs today's entry |
| `kpi_status.met` is `NULL` when `samples = 0` | Lets the UI distinguish "no data yet in this period" from "goal missed" |
| `invalid_agg` for an unsupported `agg` (added in slice 03) | Without it a typo would silently return nulls or an average |
| `metric_streak` leaves out days after today (added in slice 03) | An entry dated tomorrow, logged ahead or before a move west, would otherwise turn an active streak into `0` |
| Averages are rounded to 2 places everywhere; `met`, `progress`, `delta` and `pct_change` use the rounded value (added in slice 03) | A card never contradicts the number it shows |
| `bucket`, `agg`, `period` and `direction` are `Literal`s in the API (added in slice 04) | As in phase 3: the client gets typed unions. A bad one is a `422` of the request validation, so `invalid_bucket` and `invalid_agg` never leave the API |
| `at` is limited to the years 2 to 9998 in the API (added in slice 04) | Around the first and last years of a `date`, the edge of a period is a day Python cannot hold, which would be a `500` |
| A result too large for JSON numbers is `null` (added in slice 04) | Only sums and ratios of values around `1e308` get there |
| The dashboard switch is in the row of `/settings/metrics` and saves at once (added in slice 05) | Quicker than opening the edit form for each metric; an archived metric has none, as the dashboard leaves it out |
| Editing a KPI shows its metric as text, also an archived one (added in slice 05) | `kpi_update` never changes `metric_id`; the KPIs of an archived metric stay editable |
| A tracker's linked metric stays in its selector after it is archived (added in slice 05) | Otherwise the selector would show "None" for a linked tracker |
| Both comparisons are on every metric card, whatever the bucket (added in slice 06) | "This month vs last month" is there with the default week bucket |
| KPI cards and comparisons are of the period of today, whatever the range (added in slice 06) | Their labels say "this week"; the range is for charts and summaries |
| Without dates in the URL the range is the last 30 days and moves with the date; a range the API would refuse falls back to it (added in slice 06) | A bookmarked `/dashboard` stays current, and an edited URL never breaks the page |
| Metric and craving charts are bars for `sum` and `count`, else lines; an empty bucket is a gap (added in slice 06) | Amounts start at zero; a day without a value is not a value between its neighbours |
| Milestones are of the current run, and the progress is the share of the next milestone (added in slice 06) | A lapse starts them again; the longest streak is shown beside them |
| Each chart can be shown as a table (added in slice 06) | The values can be read without seeing or pointing at the chart |
| 5-year max span on `metric_series` | Prevents accidental or malicious huge `generate_series` queries |
| ISO Monday-start weeks | Matches Postgres `date_trunc('week', …)` and `PLAN.md`'s SQL example |
| Hard-delete KPIs (`kpi_delete`) | KPIs are configuration with no historical child rows; archiving would add unnecessary state |
| Acceptance has a metric of its own per run, fixed days and an explicit `at` (added in slice 07) | Exact values on any day of the month, also when the script runs again |
| The second user also tries `PATCH` and `DELETE` on the KPI, and the first user reads it again (added in slice 07) | A 404 then means isolation, and that nothing was changed |
