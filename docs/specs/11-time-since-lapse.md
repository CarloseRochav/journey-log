# Spec 11: Time since the last lapse

Written 2026-12-13. Not a phase of [PLAN.md](../PLAN.md): one feature on the abstinence tracker
of phase 3, after the streak timeline of [spec 08](08-streak-timeline.md). Every question and
decision is in the [decision log](#decision-log).

## Goal

A lapse has a time of day since spec 08, and the streak timeline shows it. The tracker's own
count still shows only days: "3 days". Each tracker shows how long it has been since its last
lapse, to the hour, when that lapse's time is known: "3 d 4 h since the last lapse". When it is
not known, the days stay alone, as now.

## Out of scope

- A time on the tracker's start (as in spec 08). A tracker without a lapse keeps its days alone.
- Seconds, or a count that moves every second.
- Notifications or milestones by the hour. Milestones stay in days.
- Counting runs differently. `current_days` and `longest_days` do not change.

## Design

### Function

`app.abstinence_status` gains two columns. RETURNS TABLE grows, so its file starts with
`DROP FUNCTION IF EXISTS`, as `metric_define.sql` does, and the next free migration re-applies it.

| Column | Value |
| --- | --- |
| `last_lapse_time time` | The time of the last lapse that is not voided. When the last day with lapses has several, the latest time of that day, by the rule of `abstinence_runs`: `lapse_time DESC NULLS LAST, created_at DESC, id DESC`. Null when that lapse has no time, or there is no lapse |
| `current_minutes int` | Whole minutes from `last_lapse_on + last_lapse_time` to `localtimestamp`. Null when `last_lapse_time` is null, or when that moment is after now (after a move west) |

- `localtimestamp` is in the user's time zone, which the API sets, like `current_date` in the same
  function. The lapse's date and time are wall-clock in that zone (spec 08), so the two compare
  directly.
- **The same number as the timeline.** `abstinence_runs` already gives the current run's
  `minutes` from the same moment to now. A test asserts that the two agree, so the card and the
  timeline cannot drift apart.
- `last_lapse_on` keeps its meaning. A day whose lapses all lack a time gives a null time, even
  when an earlier day had one: the last lapse is the one that counts.

### API

`StatusOut` gains `last_lapse_time: time | None` and `current_minutes: int | None`. Then
`just gen-client`. No new route.

### Web

- **`SinceLastLapse`** in `web/src/features/trackers/`. It shows
  `formatDuration(current_minutes)` (`runs.ts`) followed by "since the last lapse". When
  `current_minutes` is null it renders nothing, and the days show as now.
- **Where:** under the days on the Today card (`TrackerDays`), on the dashboard card
  (`AbstinenceCard`), and on the tracker page.
- **The tracker page's "Last:"** shows the time beside the date when it is known, with
  `formatMoment` (`runs.ts`), as the timeline does.
- **Kept current** by the status query's existing `refetchInterval` of 60 s
  (`useTrackerStatus.ts`). No timer of its own: the server's clock and the user's time zone stay
  the only source.

## Rules that are easy to break

- **A voided lapse never counts**, in the time as in the days.
- **A moment after now is never a negative duration.** It is null, and the days show alone.
- **The time is the wall clock of the user's time zone**, never the browser's. The client computes
  no duration from a date and time of its own.
- **The card and the timeline agree.** Both come from the same rule for the last lapse of a day.

## Slices

One issue, one branch and one PR each, in this order. Every slice: `just check` passes, and
`tenant-reviewer` reports no gaps. `sql-reviewer` and `test-writer` are used where SQL or tests
change.

### 01 · Status with the time

**Branch** `spec-11/01-status-time` · **Depends on** this spec

- `abstinence_status.sql` with the two columns, a migration that re-applies it, `StatusOut`,
  `just gen-client`.

**Verify**

- pytest:
  - a last lapse with a time gives that time and the minutes since it;
  - a last lapse without a time gives null for both, and the days as before;
  - no lapse gives null for both;
  - a voided last lapse is skipped for the one before it;
  - several lapses on the last day give the latest time;
  - a lapse later today than now (after a move west) gives null minutes;
  - `current_minutes` equals the current run's `minutes` from `abstinence_runs`;
  - the cross-tenant case in `test_function_coverage` still holds.
- `acceptance.sh` passes, with the two new null fields in the exact status body it expects.

### 02 · Time since the last lapse in the app

**Branch** `spec-11/02-since-lapse` · **Depends on** 01

- `SinceLastLapse` on the Today card, the dashboard card and the tracker page; the time in
  "Last:".

**Verify**

- Web tests:
  - 3 days and 4 hours read "3 d 4 h since the last lapse", and under an hour reads in minutes;
  - null minutes show the days alone, with no "since" line;
  - "Last:" shows the time when known, and the date alone otherwise;
  - each of the three places renders it.
- By hand, on the phone: log a lapse, and the Today card reads "0 min since the last lapse", then
  moves on within a minute or two.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | Lapse times show in the lapse list and the timeline. Where is the time missing? | The time everywhere a lapse shows; only the "Last:" line; the time since the last lapse | **The time since the last lapse** | This spec; "Last:" gains the time too, at little cost |

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| Computed in SQL, not in the browser | The user's time zone is the server's to apply; the browser's can differ |
| Null minutes when the last lapse has no time, even if an earlier one had one | The count runs from the last lapse; an older time would give a wrong duration |
| No timer in the component | The status already refetches every minute; a second clock could disagree with the server's |
| Days and milestones unchanged | They count calendar days, and spec 08 relies on them |
| `abstinence_status` is plpgsql now (slice 01) | Migration 0006 applies its file before 0012 adds `lapse_time`; an SQL function's columns are checked when it is created, a plpgsql one's when it runs |
| `acceptance.sh` expects the two new fields (slice 01) | It compares the whole status body, so it could not pass unchanged |
| The Trackers list shows the line too (slice 02) | It shows its days with the same `TrackerDays` as the Today card and the tracker page; leaving it out would take an option for no gain |
