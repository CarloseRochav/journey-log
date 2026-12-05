# Spec 08: Streak timeline

Issue #99. Written 2026-12-05, after phase 6's production deploy (slice 02). Not a phase of
[PLAN.md](../PLAN.md): one feature on the abstinence tracker of phase 3, built before phase 7.
Every question and decision is in the [decision log](#decision-log).

## Goal

A lapse starts the count again. The longest run is kept (`abstinence_status.longest_days`) and
every lapse is listed, but the runs themselves are not visible. The tracker page shows every run
as a timeline, newest first: when it began, when it ended, how many days it lasted, and, when the
times are known, how long it lasted to the hour. The longest is marked.

## Out of scope

- A time on the tracker's start. It stays a date; the first run's duration is unknown.
- Runs on the dashboard card. The card keeps its current days, longest and milestones.
- A chart of the runs. The timeline is a list; a chart can come later from the same function.
- `lapse_time` in the personal seed file.
- Editing a run. A run is derived: change it by changing, voiding or un-voiding a lapse.

## Design

### Table

| Table | Change | Migration |
| --- | --- | --- |
| `abstinence_lapses` | Add `lapse_time time(0)`, nullable: the time of day of the lapse, in the user's time zone, like `lapse_on` | `0012` |

- Null means unknown: every lapse logged before `0012`, and any lapse logged without a time.
- A wall-clock time beside the date, not a `timestamptz`: `lapse_on` is already a date in the
  user's time zone, so the two together are the moment as the user lived it, and a later change
  of time zone moves neither.
- No index: runs read all the lapses of one tracker through the existing
  `(user_id, tracker_id, lapse_on)` index.

### Functions

| Function | Change |
| --- | --- |
| `lapse_check(tracker_id, lapse_on, lapse_time)` | New argument. JL422 `time_in_future` when `lapse_on = current_date` and the moment is more than 5 minutes after `localtimestamp` (a device clock a little fast must not refuse "now") |
| `lapse_create(tracker_id, jsonb)` | Payload: optional `lapse_time` (`HH:MM`). Absent or null: unknown. Returns `lapse_time` |
| `lapse_update(id, jsonb)` | Payload: `lapse_time`. Absent keeps it, **null clears it** (as `craving_metric_id` on trackers). Checked when the date or the time changes. Returns `lapse_time` |
| `lapses_list(tracker_id, voided)` | Returns `lapse_time`. Order: `lapse_on DESC, lapse_time DESC NULLS LAST, created_at DESC, id` |
| `abstinence_runs(tracker_id)` | New, below |
| `export_user_data()` | No change: it takes every column with `to_jsonb`, so `lapse_time` is in the export |

The three lapse functions change `RETURNS TABLE`, so their files `DROP FUNCTION IF EXISTS` first
and become PL/pgSQL where they are SQL: migration 0006 applies these files before 0012 adds the
column (the pattern of `trackers_list` in 0008).

#### `app.abstinence_runs(p_tracker_id uuid)`

`STABLE`, `SECURITY DEFINER`, no user id, RLS through the tables. Empty for an unknown tracker.
One row per run, newest first:

| Column | Type | Meaning |
| --- | --- | --- |
| `started_on` | `date` | The tracker's start, or the day of the lapse that began the run |
| `started_time` | `time` | That lapse's time; null for the tracker's start or an unknown time |
| `started_by` | `uuid` | That lapse; null for the first run |
| `ended_on` | `date` | The day of the lapse that ended it; null for the current run |
| `ended_time` | `time` | That lapse's time; null if unknown or current |
| `ended_by` | `uuid` | That lapse; null for the current run |
| `days` | `int` | Days without a lapse, as `abstinence_status` counts them: the day of a lapse is not one, today is |
| `minutes` | `int` | From the start of the run to its end (now, for the current run), when both moments have a time; else null |
| `is_current` | `boolean` | The last run |
| `is_longest` | `boolean` | `days = longest_days` and `days > 0`. Ties: all are marked |

Rules, each with a test:

- **The same boundaries as `abstinence_status`**: the start, each non-voided lapse, today. So
  `max(days)` equals `longest_days` and the current run's `days` equals `current_days`, always.
  A test checks both on every fixture.
- **Voided lapses never split a run.** Voiding one merges its two runs; un-voiding splits them
  again.
- **Several lapses on one day are one boundary.** The run before ends at the first of them, the
  run after begins at the last, in the order `lapse_time NULLS FIRST, created_at, id`.
- **Runs of 0 days are not rows**, except the current one: two lapses on consecutive days leave
  no day between them, and the lapse list already shows them. A lapse today gives a current run
  of 0 days, whose `minutes` counts from the lapse's time.
- **Boundaries after today are ignored** (after a move west), as in `abstinence_status`. A start
  in the future gives no rows.
- `minutes` uses `localtimestamp`, in the user's time zone, which the API sets. Never negative:
  `greatest(…, 0)`.

### Errors

| Code | Detail | Where |
| --- | --- | --- |
| JL422 | `time_in_future` | `lapse_create`, `lapse_update`: today, at a time not yet reached. HTTP 422 |

### API

- `LapseIn`, `LapseChanges`, `LapseOut`: `lapse_time: time | None`, minutes only (seconds are
  refused, 422). On `LapseChanges`, absent keeps and explicit `null` clears: the model tells the
  two apart with `model_fields_set`.
- `GET /api/abstinence/trackers/{id}/runs` → `list[RunOut]`; 404 for an unknown tracker or
  another user's, like the status route.
- `just gen-client`.

### Web

- **Lapse forms** (log, edit): a time field beside the date, optional. When the date is today
  it starts at the current time, rounded down to the minute; clearing it leaves the time
  unknown. Another date starts it empty.
- **Lapse rows**: the time after the date when known (`Mar 3, 21:40`).
- **Timeline** in the tracker page's History, above the lapse list, newest first. Each run:
  - its dates, `Mar 4 → Apr 12` (`Mar 4 → today` for the current one), with the times when
    known;
  - its days, the main number;
  - its duration when `minutes` is known, `39 d 11 h` (`5 h 12 min` under a day);
  - a "Longest" badge, and "Current" on the last.
  - A run's bar is as long as its share of the longest run, so the timeline can be read at a
    glance; the numbers are text, not only the bar.
- Invalidated, with the status and the lapses, after any lapse change.

## Slices

One issue, one PR: the change is small and every layer is needed to see it.

### 01 · Streak timeline (#99)

**Build**

- Migration `0012`: `ALTER TABLE abstinence_lapses ADD COLUMN lapse_time time(0)`; then the
  files of `lapse_check`, `lapse_create`, `lapse_update`, `lapses_list` and the new
  `abstinence_runs`, in that order.
- API schemas, the runs route, error mapping for `time_in_future`, `just gen-client`.
- Lapse forms and rows, the timeline component.

**Verify** (pytest, against the real database)

- `abstinence_runs`: no lapses (one current run from the start); one lapse; a lapse today
  (current run, 0 days); two on consecutive days (no 0-day row); several on one day (first ends,
  last begins); a voided lapse (no split), then un-voided (split); a lapse after today; a start
  after today (no rows); ties for the longest.
- On every fixture: `max(days) = longest_days`, current `days = current_days`.
- `minutes`: both times known; one unknown (null); the current run against `localtimestamp`
  in a set time zone.
- `lapse_time`: created, updated, cleared with null, kept when absent; `time_in_future` today,
  accepted on a past date; seconds refused by the API.
- Cross-tenant: another user's tracker gives no runs and a 404; `test_function_coverage`
  includes `abstinence_runs`.
- The export includes `lapse_time`.

**Verify** (Vitest + by hand)

- Vitest: duration format (`39 d 11 h`, `5 h 12 min`, unknown), the time default of the form
  (today vs another date), bar widths with ties and a 0-day current run.
- By hand through `just up-prod`: log a lapse with a time, see the timeline split, void it, see
  the runs merge.

**Done**: `just check` green, tenant-reviewer and sql-reviewer with no gaps.

## Decision log

### Questions asked

| # | Question | Options | Decided | Why |
| --- | --- | --- | --- | --- |
| 1 | When to build it | Now; after the production deploy | **After the deploy of phase 6** | Important for monitoring; the deploy came first |
| 2 | What each run shows | Dates; days; time | **Dates, days and a time** | — |
| 3 | How to get a time | New optional lapse time; `created_at`; required time | **New optional `lapse_time`**, starting at now when the lapse is today; old lapses show the date only | `created_at` is when a lapse was logged, not when it happened |

### Decided without asking

| Decision | Why |
| --- | --- |
| `time` beside `lapse_on`, not a `timestamptz` | The date is already the user's local date; a moved time zone changes neither |
| No time on the tracker's start | Keeps the tracker as it is; only the first run lacks a duration |
| `days` stays the count of `abstinence_status`; `minutes` is shown beside it | Days, longest and milestones agree everywhere; the duration is extra, when known |
| 0-day runs are not rows, except the current one | They are not streaks; the lapse list shows the lapses |
| Ties for the longest are all marked | Neither run is longer |
| Not on the dashboard card | The card stays small; the timeline is on the tracker page |
| A time up to 5 minutes ahead is accepted (added while building) | "Now" comes from the phone's clock; one a minute fast would refuse the quick log |
