# Spec 03: Journal and metrics

Phase 3 of [PLAN.md](../PLAN.md). Written 2026-11-29; every question and decision is in the [decision log](#decision-log).

> **Changed by [spec 13](13-entry-time-history.md):** a date can hold several entries. What this
> spec says about `entry_exists`, the unique `(user_id, entry_date)` and the date as the list's
> cursor no longer applies, and an entry can be edited only on its own date.

## Goal

You log today's entry and metrics in under a minute, the abstinence tracker shows the days since your start date, and a second user gets 404 on your IDs.

## Out of scope

- Series, streaks, KPIs, comparisons, dashboards and the abstinence card (phase 4).
- Rendering markdown (phase 4): bodies are shown as plain text.
- Login rate limit, export, structured logging (phase 5). Azure, Neon (phase 6).
- Several entries on one date, deleting a metric, detecting that an entry changed in another tab (the last save wins).

## Design

### Tables

All are tenant tables made from `api/sql/templates/tenant_table.sql`: `user_id`, `ENABLE` and `FORCE` RLS, policy `tenant_isolation`, composite foreign keys `(user_id, …)`. The catalog tests of phase 2 now cover real tables.

| Table | Columns beside `user_id` | Migration |
| --- | --- | --- |
| `metric_definitions` | `id`, `key`, `name`, `unit`, `kind`, `min`, `max`, `default_agg`, `archived`; unique `(user_id, key)` | `0004` |
| `entries` | `id`, `entry_date`, `title` and `body` (default empty), `created_at`, `updated_at`; unique `(user_id, entry_date)` | `0005` |
| `tags` | `id`, `name` (trimmed, lowercase); unique `(user_id, name)` | `0005` |
| `entry_tags` | primary key `(user_id, entry_id, tag_id)` | `0005` |
| `entry_metrics` | `value numeric`; primary key `(user_id, entry_id, metric_id)` | `0005` |
| `abstinence_trackers` | `id`, `name`, `started_on`, `active`; unique `(user_id, name)` | `0006` |
| `abstinence_lapses` | `id`, `tracker_id`, `lapse_on`, `note`, `created_at`, `voided_at`, `void_reason` | `0006` |

- The two link tables differ from the template in one way: their primary key replaces `id` and `UNIQUE (user_id, id)`. `(user_id, tag_id)` and `(user_id, metric_id)` are indexed, as the template asks.
- Deleting an entry deletes its links and values (`ON DELETE CASCADE`). A metric is archived, never deleted.
- `void_reason` is optional, and null unless `voided_at` is set.

### Rules that are easy to break

- **`user_create` and old migrations.** Merged migration `0003` applies today's `user_create.sql`. Adding a call to `app.metrics_seed()` there is safe only because PL/pgSQL resolves it when it runs; a SQL-language body would break a rebuild from zero, and so would a `%ROWTYPE` of a later table, which is resolved at once. `0004` applies the file again for existing databases.
- **`FORCE` RLS binds the owner too.** `user_create` sets `app.user_id` with `set_config(…, true)` to seed and then restores the previous value. It cannot use a `SET` clause: the catalog demands exactly the search path. The backfill in `0004` loops over `app.users` (no RLS) the same way.
- **`ON CONFLICT DO UPDATE` fires `BEFORE INSERT` triggers.** So the archived check of the value trigger must ignore a value that already exists.
- **`numeric` accepts NaN and infinity**, and NaN sorts above everything. The database rejects both, and so does Pydantic.
- **Expected database errors** are caught inside a savepoint (`async with conn.transaction()`): `get_conn` fails when one is swallowed without it.

### Errors

A function returns no row, or false, for an ID that does not exist or belongs to another user; the API answers the same 404 to both. Expected conflicts and invalid values are raised with the SQLSTATE `JL409` or `JL422` and a code as the message, such as `entry_exists`. Functions translate unique violations themselves and check a metric ID before the foreign key does. Any other database error stays a 500.

| SQLSTATE | Codes |
| --- | --- |
| `JL409` | `entry_exists`, `key_exists`, `tracker_exists`, `values_out_of_range` (a new range excludes stored values), `lapse_before_start`, `undo_expired`, `kind_changed` (seed only) |
| `JL422` | `unknown_metric`, `invalid_value` (range or kind), `metric_archived`, `invalid_metric` (a definition), `date_in_future` |

### Functions

All are `SECURITY DEFINER SET search_path = app, pg_temp`, take no user id, and are granted to `journey_api` unless marked **owner**. Reads are `STABLE`, writes `VOLATILE`.

| Function | Does |
| --- | --- |
| `metrics_seed()` **owner** | The seven starter metrics of PLAN.md for the current user; `ON CONFLICT (user_id, key) DO NOTHING`. `user_create` calls it |
| `metric_define(jsonb)` | Creates a metric; `key_exists` |
| `metric_update(id, jsonb)` | Name, unit, range, default aggregation; not key or kind. `values_out_of_range` when the new range excludes a stored value |
| `metric_archive(id, boolean)` | Archives or restores |
| `metrics_list(boolean)` | With or without archived ones |
| `metric_upsert(jsonb)` **owner** | By key, for `seed-local`, with the checks of `metric_update`; `kind_changed` |
| `entry_create(jsonb)`, `entry_update(id, jsonb)` | Date, title, body, tags, as a whole; `entry_exists` when the date is taken |
| `entry_delete(id)`, `entry_get(id)` | `entry_get` includes tags and values |
| `entries_list(from, to, tag, cursor, limit)` | Newest first, with tags. The cursor is the last `entry_date`, which is unique per user |
| `tags_list()` | Tags used by at least one entry |
| `entry_metrics_set(entry_id, jsonb)` | Metric id → value. A value sets, null removes, an absent metric is untouched |
| `entry_log(jsonb)` | Quick log: creates the date's entry if missing, then sets the given values. Never touches title, body or tags |
| `tracker_create(jsonb)`, `tracker_update(id, jsonb)`, `trackers_list()` | `tracker_exists`; `lapse_before_start` when `started_on` would pass an unvoided lapse; `date_in_future` |
| `tracker_upsert(jsonb)` **owner** | By name, for `seed-local`, with the same checks |
| `lapse_create(tracker_id, jsonb)`, `lapse_update(id, jsonb)` | Date and note; `lapse_before_start`, `date_in_future` |
| `lapse_void(id, text)`, `lapse_unvoid(id)` | Un-voiding checks the date against `started_on` again |
| `lapse_undo(id)` | Deletes a lapse created under 60 seconds ago; `undo_expired` after that |
| `lapses_list(tracker_id, boolean)` | Unvoided by default; true returns the voided ones, which is how un-void is reached. Empty for a tracker without lapses and for an unknown one, so the route first calls `abstinence_status` and answers 404 when that has no row |
| `abstinence_status(tracker_id)` | `started_on`, `current_days`, `longest_days`, `lapses`, `last_lapse_on` |
| `user_set_timezone(text)` **owner** | Of the current user only: `app.users` has no RLS, so it filters on `current_user_id()` itself, and fails without one. Rejects an unknown time zone like `user_create` |

**Values.** A trigger on `entry_metrics` checks min and max, whole numbers for `integer`, `scale` and `duration`, 0 or 1 for `boolean`, no negative `duration`, and no new value for an archived metric. It reads the definition `FOR SHARE`, so it is `VOLATILE`, and it has no grant. `metric_update` first updates the definition and then, in a new statement, checks the stored values, so neither can slip past the other.

**Abstinence.** As in PLAN.md, with two corrections: an unknown tracker, or another user's, returns no row instead of a row of nulls, and only lapses with `voided_at IS NULL` count, in every column. "Today" is `current_date` in the user's time zone. Several lapses may fall on one date: un-voiding and moving a lapse then never collide, and streaks are the same.

### API

| Route | Success | Failure |
| --- | --- | --- |
| `GET /api/metrics`, `POST /api/metrics` | 200, 201 | 409 `key_exists`, 422 |
| `PATCH /api/metrics/{id}`, `PUT /api/metrics/{id}/archived` | 200 | 404, 409 `values_out_of_range`, 422 |
| `GET /api/entries`, `POST /api/entries` | 200, a page with `next_cursor`; 201 | 409 `entry_exists`, 422 |
| `GET`, `PUT`, `DELETE /api/entries/{id}` | 200, 200, 204 | 404, 409 `entry_exists`, 422 |
| `POST /api/entries/log` | 200, the entry | 422 |
| `GET /api/tags` | 200 | |
| `GET`, `POST /api/abstinence/trackers`, `PATCH …/{id}` | 200, 201, 200 | 404, 409, 422 |
| `GET …/trackers/{id}/status` | 200 | 404 |
| `GET`, `POST …/trackers/{id}/lapses` | 200, 201 | 404, 409, 422 |
| `PATCH /api/abstinence/lapses/{id}`, `POST …/void`, `POST …/unvoid` | 200 | 404, 409, 422 |
| `POST …/undo` | 204 | 404, 409 `undo_expired` |

- Routers depend on `current_user`, so the 401 test of phase 2 covers every route.
- Error bodies are typed and declared. A metric ID in a body that is unknown or another user's is 422 `unknown_metric`, the same for both.
- Saving an entry with values calls `entry_create` or `entry_update` and `entry_metrics_set` in one transaction.
- Text has length limits and rejects NUL and lone surrogates (422). Values are floats; NaN and infinity are 422. Pages hold 1 to 100 entries.

### Personal seed data

`api/seeds/local/personal.toml` is gitignored and never read by an agent, a test or a build. `just seed-local <email>` applies it; `api/seeds/personal.example.toml` is committed and neutral:

```toml
# Personal seed data. GITIGNORED: never commit.
[user]
timezone = "UTC"

[[abstinence_trackers]]
name = "Caffeine"
started_on = 2026-01-01

[[metrics]]
key = "caffeine_craving"
kind = "scale"
min = 0
max = 5
default_agg = "avg"
```

- A command of the `journey` CLI: `tomllib`, Pydantic with unknown keys forbidden, then `app.*` functions as `journey_owner`, with `app.user_id` and then the time zone set, in one transaction.
- Safe to rerun: trackers upsert by name and update `started_on`, metrics upsert by key. Only keys in the file are written. `[user]` and the lists are optional.
- A metric without a `name` gets one from its key: `Caffeine craving`.
- Errors name the place in the file, never a value from it: no Pydantic inputs, TOML excerpts or text from the database. The CLI's usual `message_primary` is not printed here: an unknown time zone, or a failed cast, quotes the value.
- The recipe first checks that the file exists, then mounts only `api/seeds/local`, read-only, into the `migrate` service. `api/.dockerignore` excludes `seeds/local`.

### Web

- New dependencies: TanStack Table and TanStack Form.
- `/` is quick log: inputs for the active metrics for today, the days count of active trackers, and "Log a lapse". Logging one shows an Undo toast for about 10 seconds; the database allows 60, so a slow request still works.
- `/entries` (range and tag in the URL), `/entries/new`, `/entries/{id}`: body in a textarea that grows with its text, shown with `whitespace-pre-wrap`.
- `/settings/metrics`: add, rename, change the range, archive, restore.
- `/trackers`, `/trackers/{id}`: add and edit trackers; lapse history, editing a lapse's date, void with an optional reason, a "show voided" switch with un-void.
- "Today" is computed in the user's time zone, from `GET /api/auth/me`, not the browser's.

## Slices

One GitHub issue, one branch and one PR each, in order. Each depends on the one before.

### 01 · Metric definitions and starter metrics

**Branch** `phase-3/01-metric-definitions` · **Depends on** phase 2

- Migration `0004`: table `metric_definitions`, the metric functions, `user_create` seeding, backfill. `metric_upsert` and value checks come in later slices.

**Verify** (pytest, against the real database)

- A new user has the seven starter metrics; two users from before `0004` each have them after it. The test stops a migration at `0003` and inserts into `app.users` as the owner: there, `user_create` calls a function that does not exist yet. Two, because a loop that sets the tenant once would seed only the first.
- Seeding again adds nothing and changes nothing the user edited.
- `app.current_user_id()` after `user_create` is what it was before, set or unset (an unset setting becomes an empty string, not null), and a failed `user_create` leaves no user or metrics.
- The schema rebuilds from zero, with the edited `user_create.sql` inside `0003`.
- A key clashes only within one user; key and kind cannot change; unknown kinds and a min above max are rejected.
- Archived metrics are hidden by default and can be restored.
- `journey_api` cannot execute `metrics_seed`; the list of allowed functions is updated.
- Another user's metric cannot be listed, updated or archived.

### 02 · Entries, tags and values

**Branch** `phase-3/02-entries` · **Depends on** 01

- Migration `0005`: `entries`, `tags`, `entry_tags`, `entry_metrics`, the value trigger, entry functions, and the stored-value check in `metric_update` (PL/pgSQL, so the edited file still runs inside `0004`).

**Verify** (pytest, against the real database)

- A second entry on a date is refused with `entry_exists`, also when an entry is moved to it.
- `entry_log` twice on a date leaves one entry, keeps title, body and tags, and keeps values it was not given.
- Each kind accepts its limits and rejects what is outside, including NaN, infinity and fractions.
- An archived metric takes no new value, but a stored one can be changed and removed.
- A range that excludes a stored value is refused, also when the value is written at the same time.
- Paging through entries, with and without a tag and a range, returns each once.
- Deleting an entry deletes its tags' links and values, and not the tags or metrics.
- For each of the four tables: another user's rows cannot be read, changed, deleted or referenced.
- `entry_metrics_set` and `entry_log` with another user's metric raise `unknown_metric`, like with an unknown one.

### 03 · Metrics and entries API

**Branch** `phase-3/03-journal-api` · **Depends on** 02

- `metrics/` and `entries/` packages, error mapping, regenerated client.

**Verify**

- pytest: a second user gets 404 on every route with an entry or metric ID, with the same body as an unknown ID.
- pytest: every new route answers 401 without a cookie.
- pytest: each 409 and 422 code has its declared body; NUL, NaN, infinity and oversized input get 422.
- pytest: an invalid value saved with an entry saves neither, and the request after it works.
- pytest: a foreign metric ID in a body is answered like an unknown one.

### 04 · Abstinence

**Branch** `phase-3/04-abstinence` · **Depends on** 03

- Migration `0006`: trackers and lapses, their functions, `abstinence_status`, routes, regenerated client.

**Verify** (pytest, against the real database)

- Started on Mar 1 without lapses, on Mar 28 the count is 28.
- A lapse resets `current_days` and keeps `longest_days`; two lapses on a date count as two.
- A voided lapse affects neither `current_days` nor `longest_days`, nor the lapse count and last date; un-voiding restores all four.
- A voided lapse is absent from the default list and present in the voided one.
- Undo inside 60 seconds removes the row; after it, 409 `undo_expired` and the row is kept.
- Changing a lapse's date recomputes the status; dates before the start or in the future are refused, also on un-void and when `started_on` moves.
- The day changes at midnight in the user's time zone.
- An unknown tracker gives no row and 404, also for its lapses; an own tracker without lapses gives an empty list.
- For both tables: another user's rows cannot be read, changed, voided, undone or referenced, and the API answers 404.

### 05 · `seed-local`

**Branch** `phase-3/05-seed-local` · **Depends on** 04

- `journey seed-local`, `just seed-local <email>`, the example file, `metric_upsert`, `tracker_upsert` and `user_set_timezone` (migration `0007`), `.dockerignore`, README and AGENTS.md.

**Verify** (pytest with `personal.example.toml` or a temporary file; never `api/seeds/local/`)

- Applying the example twice gives the same rows with the same IDs.
- A changed `started_on` updates the tracker and keeps its lapses; a start past an unvoided lapse is an error.
- A changed kind, a range that excludes stored values, an unknown key, invalid TOML, an unknown time zone, a start date in the future or an unknown email exits non-zero, changes nothing, and prints no value from the file and no traceback.
- Another user's time zone, and their tracker or metric with the same name or key, are untouched. `user_set_timezone` fails without a current user.
- `journey_api` cannot execute the three functions.
- `just seed-local` without the file fails with a message and creates no directory.
- The built image contains no `seeds/local`, and git tracks nothing in it.

### 06 · Metrics settings page

**Branch** `phase-3/06-metrics-settings` · **Depends on** 05

- `/settings/metrics` with TanStack Form.

**Verify** (by hand in a browser)

- Add, rename, change the range, archive and restore a metric.
- A taken key and a range that excludes stored values show a message and keep the input.

### 07 · Entry list and editor

**Branch** `phase-3/07-entries-ui` · **Depends on** 06

- `/entries` with TanStack Table, `/entries/new`, `/entries/{id}` with TanStack Form and metric inputs.

**Verify** (by hand in a browser)

- The range and tag are in the URL and survive a refresh; older pages load.
- Create, edit and delete an entry with tags and values; clearing a value removes it.
- A taken date shows a message with a link to that entry.
- An unknown ID, and another user's, show the same not-found page.
- Line breaks in a body are kept, the textarea grows with its text, and `<script>` in a body shows as text.

### 08 · Quick log, trackers and lapses

**Branch** `phase-3/08-quick-log` · **Depends on** 07

- Quick log on `/`, tracker pages, "Log a lapse" with Undo.

**Verify** (by hand in a browser)

- Today's metrics are logged in under a minute, and logging again keeps the entry's text.
- The count equals the days since the start date.
- After logging a lapse, Undo removes it; the toast disappears after about 10 seconds, and an expired undo shows a message.
- Voiding a lapse and un-voiding it change the count there and back; editing its date updates the count.
- With the browser in another time zone than the user, today is the user's day.

### 09 · Acceptance through nginx

**Branch** `phase-3/09-acceptance` · **Depends on** 08

- `.github/scripts/acceptance.sh` also logs a day, reads it back, adds a tracker and reads its days; the CI job creates a second user, who gets 404 on both IDs.

**Verify**

- `acceptance` is green on the PR, and fails when an isolation policy is weakened to `USING (true)` by a throwaway migration (never merged).
- By hand, through `just up-prod`: the goal of this phase, all three parts.
- By hand: `just seed-local` with the personal file, run by its owner, not by an agent.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | The spec and issues do not exist; how to proceed? | Spec and issues only (recommended); spec, issues and slice 01; wait for a spec written elsewhere; slice 01 without a spec | **Spec and issues only** | Slice 01 starts after the spec is merged |
| 2 | Can a date hold several entries? | One (recommended); several | **One** (replaced by [spec 13](13-entry-time-history.md)) | A metric has one value per day; quick log creates or updates; the date is the cursor |
| 3 | Where are starter metrics seeded? PLAN.md said the migration, which cannot seed later users | `user_create` plus backfill (recommended); CLI command; button in settings | **`user_create` plus backfill** | Edits a function that a merged migration applies; see the rules above |
| 4 | What happens to a lapse logged by mistake? | Allow delete (recommended); void, keep the row; strictly permanent | **Void, narrowly**: `voided_at` and `void_reason`; status and the list filter `voided_at IS NULL`; un-void allowed. Plus editing a lapse's date and an Undo toast that hard-deletes | History survives, except within the undo window |
| 5 | Who enforces the undo window? | Database, 60 s (recommended); database, 10 s; the toast only | **Database, 60 s** | The toast shows about 10 s; later only void works |
| 6 | What format is the personal seed file? | JSON (recommended); SQL | **Neither: the existing TOML**, with `tomllib`, Pydantic and `app.*` functions, upserts, `just seed-local <email>` and a committed example. Tests use only the example | Needs owner-only upsert functions |
| 7 | How are markdown bodies shown? | Plain text for now (recommended); `react-markdown` | **Plain text**, `whitespace-pre-wrap` and an auto-growing textarea | Rendering is a phase 4 issue: `react-markdown` and `remark-gfm`, no `rehype-raw`, a test that `<script>` renders as text |

The user approved the plan this spec is written from.

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| `abstinence_status` moves here from phase 4 | This phase is done when the tracker shows days since the start; the card stays in phase 4 |
| `metric_update`, not in the original catalog | PLAN.md lets you rename metrics |
| Key and kind cannot change | Stored values would change meaning |
| A voided list, reached by a switch | The default list hides voided lapses, and un-void needs a way to find them |
| Several lapses on one date | One per date would let un-void and date edits fail |
| A lapse cannot be before the start or in the future | Both would corrupt the streak computation |
| `entry_log` beside `entry_create` | Quick log must not overwrite text, and must not race with another tab |
| 404 for foreign IDs, no 403 | 403 would reveal that the ID exists |
| Custom SQLSTATEs | Expected errors are told apart from bugs without parsing messages |
| Today comes from the stored time zone | The browser's can differ, and the database uses the stored one |
| Seed errors never show values | The file holds the most sensitive data in the app |
| UI checked by hand | `web/` has no test runner; the phase 4 markdown issue adds one |
| Acceptance checks `me` as the second user, and both IDs as the first user after the 404s | A 404 then means isolation, not a missing session or a missing row |
| Acceptance accepts one more day after midnight UTC | The day is logged and the count read in separate requests |
