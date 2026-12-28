# Spec 13: Entry time, several entries per date, history

Written 2026-12-27. Not a phase of [PLAN.md](../PLAN.md): three changes to the entries of
[spec 03](03-journal-metrics.md). It replaces decision 2 of that spec, one entry per date. Every
question and decision is in the [decision log](#decision-log).

## Goal

An entry shows its hour and minutes. A date can hold several entries, and the list groups them by
date and orders them by time. An entry can be edited only on its own date, and shows what was
changed in it and when.

## Out of scope

- Recovering edits made before slice 03: the old text was overwritten.
- Restoring an old version, or a history of deleted entries.
- Warning that an entry changed in another tab: the last save still wins, but the history now
  keeps what it replaced.
- History for study notes, metrics or trackers.

## Design

### Time

`app.entries` gains `entry_time time(0)`, nullable: the wall clock in the user's time zone, like
`lapse_time` of [spec 08](08-streak-timeline.md). Null is unknown.

- **Existing entries:** `created_at` in the user's time zone, when that falls on `entry_date`.
  Otherwise null: an entry written on another day has no known time.
- **`entry_create`** takes an optional `entry_time`; absent is null. The form starts with now.
- **`entry_update`:** an absent `entry_time` keeps the stored one, so a tab opened before the
  release does not erase it. An explicit null clears it.
- **`entry_log`** sets the time only when it creates the entry: now for today, null for another
  date.

### Editing only on its own date

An entry can be changed only while `entry_date = current_date`, which is in the user's time zone,
as the API sets it. Outside that day, its text, tags, values and time are read-only.

- `entry_update` and `entry_log` raise `JL409` `entry_locked` for a stored entry of another date.
  The entry is read `FOR UPDATE`, so the check and the write see the same row.
- `entry_date` cannot change: `entry_update` raises `entry_locked` when the payload's date
  differs. A wrong date is corrected by deleting the entry and creating another.
- **Creating is allowed for any date**, by `entry_create` and by `entry_log`. An entry for another
  date is read-only once saved; one for a future date opens on its day.
- **Deleting is allowed on any date.**
- A replayed create ([spec 09](09-cold-start.md)) returns the stored entry, also after midnight:
  it changes nothing.
- **No way around it.** Today the API saves values with a second call, `entry_metrics_set`, which
  would skip the check. `entry_update` therefore takes `metrics` too, as `entry_create` does, and
  `journey_api` loses its grant on `entry_metrics_set`.

### Several entries per date

- `UNIQUE (user_id, entry_date)` goes. An index on
  `(user_id, entry_date, coalesce(entry_time, '00:00'), id)` serves the list.
- **`is_day_log boolean`** marks the entry that quick log writes to, one per date at most: a
  unique index on `(user_id, entry_date) WHERE is_day_log`. `entry_log` upserts on it. Existing
  entries get true, and new ones from `entry_create` get false.
- `entry_exists` goes from the functions, the API and the web app.

**Values** stay on their entry, so a date can hold several of one metric:

| Function | Change |
| --- | --- |
| `metric_series`, and `kpi_status` through it | None: a bucket already combines its values with the aggregation |
| `metric_streak` | Each date counts once: `DISTINCT`. A date qualifies when any of its values does |
| `metric_summary` | The latest value is that of the latest time on the latest date, then the highest id |

### List

Order: `entry_date DESC, coalesce(entry_time, '00:00') DESC, id DESC`. Entries without a time are
last in their date.

- The cursor holds all three, compared as a row. By date alone, the rest of a date that a page
  ends in would be skipped. In the API it is an opaque string; a malformed one is 422.
- A date can continue on the next page. The web app groups the loaded entries, not each page.

### History

`app.entry_revisions` is a tenant table from the template: `id`, `entry_id`, `changed_at`,
`changes jsonb`. It has a composite foreign key to `entries` with `ON DELETE CASCADE`, and an
index on `(user_id, entry_id, changed_at)`.

- `changes` holds only the fields that changed, each with its old and new value:
  `{"title": {"from": "A", "to": "B"}, "metrics": {"<metric id>": {"from": 3, "to": null}}}`.
- `entry_update` and `entry_log` write it through one owner-only function, in the transaction of
  the change. One save is one row. Creating an entry writes none.
- A save that changes nothing writes no row, and leaves `updated_at` as it is.
- `entry_revisions_list(entry_id)`: newest first. No limit, since an entry changes on one day only.
- Nothing updates or deletes a row, except deleting the entry or the user.
- The table is part of `export_user_data`, and so of the CSV zip.

### API

| Route | Change |
| --- | --- |
| `POST /api/entries` | Takes `entry_time`; no `entry_exists` from slice 02 |
| `PUT /api/entries/{id}` | Takes `entry_time`; 409 `entry_locked` |
| `POST /api/entries/log` | 409 `entry_locked` |
| `GET /api/entries` | Items have `entry_time`; the cursor is a string from slice 02 |
| `GET /api/entries/log?date=` | New in slice 02: the date's quick log entry, or null |
| `GET /api/entries/{id}/revisions` | New in slice 03; 404 for an unknown entry or another user's |

### Web

- **Entry:** the date and time under the title. No Edit button outside its date, but a note:
  "Entries can be edited only on their own date."
- **Form:** a time input beside the date. When editing, the date is text, not an input.
- **After midnight:** a refused save shows a message and keeps the typed text as its draft.
- **List:** a heading per date, and under it each entry's time, title and tags.
- **Quick log** reads its entry from the new route, not the first entry of the date.
- **History:** a collapsed section in the entry, shown only when it has revisions. Each one has
  its time and the changed fields, before and after. Bodies show as plain text.
- **`daily.csv`** gains a `Time` column after `Date`, and keeps one row per entry.

## Rules that are easy to break

- **Merged migrations run today's SQL files.** `0005` applies `entry_get.sql` and
  `entries_list.sql` before the new columns exist. SQL-language bodies are checked at once, so
  both become PL/pgSQL, and a grown `RETURNS TABLE` needs `DROP FUNCTION IF EXISTS` first, as in
  `lapses_list.sql`. `tables/entries.sql` is not edited: the new migration alters the table.
- **`FORCE` RLS binds the owner.** The time backfill loops over `app.users` and sets
  `app.user_id`, as `0004` does. Without it, no row is updated and nothing fails.
- **The lock is in SQL.** Hiding the Edit button is not the rule.
- **"Today" is the user's**, never the browser's or UTC.
- **Tests and `acceptance.sh` log past dates.** A second log of a past date is now refused, so a
  rerun of `acceptance.sh` first deletes the earlier day that the last run left.
- **Slice 02 cannot be undone** once a date has two entries.

## Slices

One issue, one branch and one PR each, in this order. Every slice: `just check` passes, and
`tenant-reviewer` reports no gaps. `sql-reviewer` and `test-writer` are used where SQL or tests
change. Each takes the next free migration number.

### 01 · Entry time and same-day editing

**Branch** `spec-13/01-entry-time` · **Depends on** this spec

- `entry_time` with its backfill, the lock, `entry_update` with values, the revoked grant, the
  API, `just gen-client`, `daily.csv`, the form, the entry and the list's time.

**Verify**

- pytest:
  - the backfill, for two users in different time zones: created on the date gives the local
    time, created on another day gives null;
  - an update without `entry_time` keeps it, and null clears it;
  - an entry of today can be changed; yesterday's and tomorrow's give `entry_locked`, in
    `entry_update` and in `entry_log`, and nothing is changed;
  - the lock follows the user's time zone, on both sides of midnight;
  - a changed date gives `entry_locked`; creating and deleting work on any date;
  - an invalid value in an update saves nothing;
  - `journey_api` cannot execute `entry_metrics_set`;
  - another user's entry still answers 404, never `entry_locked`.
- Web tests: the time in the entry and the list; no Edit button on a past entry; a locked save
  shows its message and keeps the draft.
- `acceptance.sh` passes twice in a row on the same database.

### 02 · Several entries per date

**Branch** `spec-13/02-many-per-date` · **Depends on** 01

- The constraint, `is_day_log`, the cursor, the streak and the summary, the quick log route, the
  grouped list. PLAN.md no longer says one entry per date.

**Verify**

- pytest:
  - two entries on a date, by create; two quick logs on a date leave one;
  - quick log leaves an entry written by hand on that date untouched;
  - two quick logs at once leave one entry;
  - paging returns each entry once with page size 1, over a date with equal and missing times,
    with a tag and a range;
  - two qualifying entries on a date count as one day of a streak;
  - a sum adds both values of a date, and the latest value is that of the latest time;
  - another user's quick log entry is never returned.
- Web tests: a date split over two pages has one heading; quick log shows its own entry's values.

### 03 · Entry history

**Branch** `spec-13/03-entry-history` · **Depends on** 02

- `entry_revisions`, its functions, the route, the export, the History section.

**Verify**

- pytest:
  - each field, a tag and a value set, changed and removed are recorded with old and new;
  - one save of text and values gives one row; one that changes nothing gives none and keeps
    `updated_at`; a refused save gives none;
  - quick log records its changes, and creating an entry records none;
  - deleting the entry deletes its history;
  - the cross-tenant tests of a tenant table; 404 for another user's entry;
  - the export has the table, and `backup-test.sh` passes.
- Web tests: no section without revisions; before and after for text, tags and values, also of an
  archived metric; `<script>` in an old body shows as text.

## Decision log

### Asked for or approved by the user

| # | Topic | Decision | Consequences |
| --- | --- | --- | --- |
| 1 | The time of an entry | An editable `entry_time`, starting with now | Not `created_at`, which is wrong for an entry of another day |
| 2 | Several entries on a date | Yes, grouped by date and ordered by time | Replaces decision 2 of spec 03 |
| 3 | Quick log with several entries | One marked entry per date | It no longer adds values to an entry written by hand |
| 4 | Values with several entries | They stay on each entry | A date's values are combined by the metric's aggregation |
| 5 | Order | Newest first, dates and times | Entries without a time are last |
| 6 | History | Every change, with old and new values | Starts with slice 03 |
| 7 | Editing | Only on the entry's own date | Existing past entries become read-only with slice 01 |
| 8 | Deleting | Any date; proposed as an assumption, approved with the plan | The way to correct a wrong date |

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| A flag for quick log's entry, not "the first of the date" | A unique index keeps two quick logs at once from making two entries |
| The date is fixed when editing | Moving an entry to another date would lock it at once |
| `entry_update` takes the values in slice 01 | A separate call would skip the lock, and later split one save into two history rows |
| History written by the functions, not by triggers | One save touches three tables; triggers would give several rows |
| Old and new value in each row | Each row reads on its own, at the cost of storing a changed body twice |
