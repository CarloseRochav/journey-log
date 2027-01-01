# Spec 09: Cold start and safe retries

Written 2026-12-11, after production acceptance (spec 06, slice 05) failed on the phone. Not a
phase of [PLAN.md](../PLAN.md). Every question and decision is in the
[decision log](#decision-log). The web app's own cold start is [spec 10](10-web-shell.md).

## Goal

The phone never shows "Cannot reach the server" because the server was asleep. A save that
was sent once is stored once, however often the app retries it, and an older retry never
overwrites a newer save. Text typed into a form survives a failed save, a reload or a crash.
Neon still sleeps when nobody uses the app.

## Out of scope

- Keeping `web` warm. It stays at `minReplicas: 0`; caching its shell or moving it is spec 10.
- Offline use: queuing saves while the phone has no network, and syncing them later.
- A faster cold start through a smaller image. It is measured below, not changed.
- Versioning every record against concurrent edits. Study notes already have their
  `updated_at` check (spec 07); other records stay last-write-wins, but in order (slice 04).

## What happened

Both apps scale to zero (spec 06). From the logs of 2026-12-11 02:03–02:05 UTC:

| UTC | Event |
| --- | --- |
| 02:03:30 | The phone's request wakes `web` (0 → 1) |
| 02:04:07 | `web` is ready, 37 s later. The page loads, slowly but without an error |
| 02:04:19 | The page's API calls wake `api` (0 → 1) |
| 02:04:34, 02:04:56 | Two requests are abandoned by the app after its 15 s timeout (nginx logs 499, `upstream_status "-"`) |
| 02:04:57 | `api` answers. Every later request takes under half a second |

The same pattern is behind every 499 since 2026-12-09, one save included (2026-12-10 01:52).
Each time nginx had no upstream answer, so the API never received the request: no data was
lost or half written.

### Where the api's ~40 s go

Measured on all 12 cold starts of `api` from 2026-12-09 to 2026-12-11, from the system log's
`TimeStamp_s`:

| Step | Time |
| --- | --- |
| Request → replica scheduled → image pull starts | ~3 s |
| Pull (85 MiB) | 2.5–4.9 s |
| **Pulled → container created** (Azure unpacks the image on the node) | **11–31 s**, usually ~31 s |
| Python imports and uvicorn startup (`Started server process` → `Application startup complete`) | ~1.5 s |
| Startup probe interval (`periodSeconds: 3`) | up to 3 s |
| Neon waking at the first query | a few seconds; once over the 5 s health timeout (503, 2026-12-10 00:30:04) |

Nothing runs migrations at startup: the image's command is `uvicorn`, and migrations run only in
`deploy.yml` through `just release-migrate`. The largest part is Azure's, not the app's.

## Design

### Warm api (slice 01)

`api` gets `minReplicas: 1`, and shrinks from 0.5 vCPU / 1 GiB to **0.25 vCPU / 0.5 GiB**.
`web` stays at `minReplicas: 0`.

**Cost.** Consumption plan, eastus2, from Azure's retail price list (2026-12-10). An idle
replica is billed $0.000003 per vCPU-second and $0.000003 per GiB-second. A 30-day month is
30 × 86,400 = 2,592,000 s.

| Size | vCPU | Memory | Per month |
| --- | --- | --- | --- |
| Today, 0.5 vCPU / 1 GiB | 0.5 × 2,592,000 × $0.000003 = $3.89 | 1 × 2,592,000 × $0.000003 = $7.78 | **$11.66** |
| Slice 01, 0.25 vCPU / 0.5 GiB | 0.25 × 2,592,000 × $0.000003 = $1.94 | 0.5 × 2,592,000 × $0.000003 = $3.89 | **$5.83** |

Seconds spent serving requests are billed at the active vCPU rate ($0.000024), which for one
person is cents. The subscription's monthly free grant can lower either figure a little; it is
not counted here.

**The one-week check.** 1 GiB was chosen for Argon2 at each login (spec 06). Before the change,
the baseline is read from the api's request logs (`duration_ms`, by `route`) for the 7 days
before it. For 7 days after it, the same query runs, and the api goes **back to 0.5 vCPU /
1 GiB** if any of these holds:

- **Memory:** the `WorkingSetBytes` metric of `api` goes above **75 % of 0.5 GiB (384 MiB)** at
  any point.
- **Out of memory:** any restart of `api` that is not a deploy: an `OOMKilled` reason in the
  system logs, or a `RestartCount` that grows.
- **Slower:** the p95 of `duration_ms` over the week is more than **1.5 times** the baseline's,
  for `POST /api/auth/login` or for all other routes together (`/api/health` left out).

Going back is one `deploy_main create` with the old size (infra/README.md). The result goes into
the decision log either way.

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(7d)
| where ContainerAppName_s == 'api' and Log_s has 'duration_ms'
| extend j = parse_json(Log_s)
| where tostring(j.route) != '/api/health'
| extend route = iff(tostring(j.route) == '/api/auth/login', 'login', 'other'),
         d = todouble(j.duration_ms)
| summarize p50 = percentile(d, 50), p95 = percentile(d, 95), n = count() by route
```

**The baseline**, saved 2026-12-11 for the 7 days before the change (0.5 vCPU / 1 GiB):

| | Requests | p50 | p95 |
| --- | --- | --- | --- |
| Login | 7 | 586 ms | 651 ms |
| Other routes | 657 | 1011 ms | 1771 ms |
| `WorkingSetBytes`, daily maximum | | 59–63 MB | |
| `RestartCount` | | 0 | |

So the limits are: login p95 above **977 ms**, other routes' p95 above **2657 ms**, memory above
384 MiB. Seven logins make a noisy p95: a login over the limit is checked against its own log
line (a cold Neon, for one) before it counts.

**The result**, read 2027-01-01 over the 20 days since the change (2026-12-12 01:37 UTC), not only
the first 7, as few requests were made: **the api stays at 0.25 vCPU / 0.5 GiB.**

| | Limit | Requests | p50 | p95 or maximum |
| --- | --- | --- | --- | --- |
| Other routes, first 7 days | 2657 ms | 43 | 244 ms | 1463 ms |
| Other routes, all 20 days | 2657 ms | 100 | 217 ms | 1337 ms |
| Login | 977 ms | 1 | | 1783 ms |
| `WorkingSetBytes`, daily maximum | 384 MiB | | | 58–62 MiB |
| `RestartCount` | 0 | | | 0 |

- **The login over the limit does not count.** It was the first request to use the database
  after the deploy, 23 minutes before, so Neon was most likely asleep. But one login says little about
  Argon2 at 0.25 vCPU: that is not measured yet.
- **No container ran out of memory.** Azure replaced the replica three times without a deploy
  (2026-12-16, 12-22 and 12-31). The first two ended with exit code 0; the log has no exit code for
  the third, and no out-of-memory event for any.

**Spec 06 changes with it.** Its Container Apps table ("Scale: min 0, max 1, for both") and its
rollout note ("The `api` keeps `minReplicas` 0") are updated by slice 01.

### Database connections (slice 01)

- **`connect_timeout` from 2 s to 10 s.** A connection opened while Neon wakes can take several
  seconds; at 2 s it fails, and the request gets a 503. The pool's own wait
  (`POOL_TIMEOUT_SECONDS`) goes from 10 s to 12 s, so a 10 s connect fits inside it, and
  stays below the app's 15 s per attempt.
- **Validated on checkout, as now.** `check=AsyncConnectionPool.check_connection` replaces a
  connection that died while Neon slept, before a request uses it. A test covers the first
  request after the database dropped every connection.
- **No keepalive.** Nothing queries the database on a timer: liveness and readiness probe the
  port only (`infra/main.bicep`), and the pool has no periodic check. A test keeps it so.
- **Neon must still sleep.** With the api warm, the pool keeps `min_size=1` open to Neon's
  pooler. After the deploy, Neon's console must show the compute suspended within ~5 minutes of
  the last request. **If it does not**, the pool goes to `min_size=0`, `max_size=3`, and
  `max_idle=60` s, so no connection outlives a minute of quiet, and the check runs again.

### Drafts (slice 02)

Spec 07's study drafts (`web/src/features/study/drafts.ts`) become one module for every form,
`web/src/lib/drafts.ts`, with the same guards: every `localStorage` access in `try`/`catch`, and
without storage there is no draft.

- **Forms:** quick log (today), the entry editor, the lapse form, the KPI form, the metric and
  tracker forms, and study notes as now.
- **Key:** `draft:<user id>:<form>:<record id or "new">`. The user id keeps one person's drafts
  from another's on a shared browser. It comes from `GET /api/auth/me`, which gains `id` in this
  slice (`UserOut`, `just gen-client`, and `acceptance.sh`'s expected body), and is read from the
  current session's answer each time, never from a value kept across a logout.
- **Old study drafts** (`study-draft:<note id>`, `study-draft:new:<topic id>`) carry no user id.
  Each is moved to the new key only when its owner opens that note or topic, which the API has
  just returned under RLS, never in bulk at login: otherwise whoever logs in first on a shared
  browser would get another account's drafts.
- **A new record's client id lives in its draft** (slice 03). It is made once, when the form
  opens for a new record, stored with the draft, and sent by every attempt, a reload included.
  Only a successful save or "Discard" replaces it, so a create whose answer was lost and is
  saved again after a reload still finds its row.
- **Life:** written while typing (debounced), offered on open when it differs from the server's
  values, removed by a successful save or by "Discard".
- **Logout clears them** (question 3): every draft of that user, study drafts included, which spec 07
  left in place. When unsaved drafts exist, logout asks first ("You have unsaved text.
  Log out and discard it?"). A session that ends by itself (a 401) clears nothing: the next
  login of the same user offers them again.

### Client ids (slice 03)

Every create takes an `id` the client made (`crypto.randomUUID()`), so a retry of the same create
finds the row the first attempt made.

| Route | Function |
| --- | --- |
| `POST /api/metrics` | `metric_define` |
| `POST /api/kpis` | `kpi_create` |
| `POST /api/entries` | `entry_create` |
| `POST /api/abstinence/trackers` | `tracker_create` |
| `POST /api/abstinence/trackers/{tracker_id}/lapses` | `lapse_create` |
| `POST /api/study/topics` | `study_topic_create` |
| `POST /api/study/notes` | `study_note_save` (its create path) |

`POST /api/entries/log` has no id: it is already an upsert on the date, so a retry writes the
same values to the same entry.

**Study notes.** `study_note_save` takes the update path when its payload has `id`, and the PUT
route adds it. A create's client id would take that path, find no row, and fail. The create's id
therefore goes to SQL as `new_id`; the route, not the payload, decides create or update; and the
update path keeps answering "no row" for an id that does not exist, never inserting it.

- **Validated as a UUID.** The request model types `id` as `UUID`; anything else is the usual
  422. The nil UUID is refused too. `id` is optional in the API, so `acceptance.sh` and older
  clients keep working, and the server makes one when it is missing. The web app always sends
  one.
- **In SQL, in this order:**
  1. **The replay first.** Before any validation, the function reads the row with that id **as
     the current user, under RLS**, straight from the table: voided, archived and trashed rows
     included, never through a getter that hides some. Found: it is this user's own earlier
     attempt. The function returns that row, and the route answers as the first attempt did
     (201 with the row), whatever the body says this time. First, because the validations can
     change their answer in between: a metric archived, a topic archived, a tracker's start
     moved. A create that was stored must not turn into a 422 on its retry.
  2. The validations, as today.
  3. `INSERT … ON CONFLICT (id) DO NOTHING`. Nothing inserted: the row is read once more under
     RLS (the same user's attempt may have committed in between) and returned if found.
     Otherwise the id belongs to another user: uniqueness checks ignore RLS, so the conflict
     still fires. The answer is a **409 `id_taken`**, a conflict like any other, with nothing
     about the other row. The same answer for any id another user holds, so it says only
     "taken". Step 1 reveals nothing more: it reads only the caller's own rows.
- Other unique keys keep their own 409s (a tracker's name, a metric's key, a topic's title among
  its siblings), checked as before, after the id.
- **A deleted row frees its id.** Entries, KPIs and purged notes are deleted for good, so a
  create's retry that arrives after its own record's delete would create it again. Slice 04's
  queue prevents it: see below.
- Functions still take no user id: the id is the record's, and RLS decides whose it is.

### Waiting and retrying (slice 04)

Today a request that gets no answer in 15 s fails, and the page shows "Cannot reach the server".

- **Waiting.** When a request is unavailable (no answer, a 502, 503 or 504), the app shows
  "Waking up the server…" and polls `GET /api/health` every 3 s for up to **90 s**. When the
  health check answers `ok`, the request is sent again. After 90 s the current error shows, with
  its "Try again".
- **What is retried automatically.** Queries; creates (each has its client id); `PUT` and
  `PATCH`; void, unvoid, undo and the deletes. **Never login**: each attempt counts against the
  email's and the address's limits (spec 05, spec 06). Logout is not retried either: the
  session's cookie is removed locally anyway.
- **One pending save per record.** Saves are queued by record (`route + record id`, or the
  client id of a create). While one is in flight, a newer save of the same record replaces any
  queued one, and a retry that has been superseded is dropped. So the order the user saved in is
  the order the server sees, and an old retry cannot overwrite a newer save. A delete of a
  record drops every queued or pending retry of its create and its saves, so a retry can never
  bring a deleted record back.
- **A conflict after a timeout is checked first.** When an attempt had no answer, the server may
  have applied it. A 409 or 404 on the retry is then checked before an error shows:
  - after a `PUT` or `PATCH`, the record is read again; if it holds what was sent, the save
    succeeded. Study notes' `stale_note` is the main case: the first attempt moved
    `updated_at`, so the retry's copy looks stale.
  - after a delete or an undo, a 404 means it is done.
  - a create needs no check: its retry answers with the stored row (slice 03, step 1).
  - otherwise the error shows, and the form keeps its draft (slice 02).
- **Per attempt** the timeout stays 15 s (`web/src/main.tsx`).

### Rules that are easy to break

- **A probe or a timer that queries the database keeps Neon awake.** Only the startup probe may
  touch it.
- **`id_taken` must not differ by owner.** The same answer for every id held by another user,
  with no row data, and no faster or slower path that would tell them apart.
- **The replay returns the stored row, not the request's.** A retry with a changed body must not
  change what was stored, nor be reported as if it had.
- **Login is never retried automatically.**
- **A draft key without the user id leaks text between accounts** on one browser, and so does
  moving old study drafts in bulk.
- **A new client id per attempt or per reload is no client id.** It is made once per new record
  and kept in the draft until a successful save.
- **The replay is looked up before the validations**, and in the table, not through a getter.
- **The client ids are UUIDs.** A string that is not one never reaches SQL.

## Slices

One issue, one branch and one PR each, in this order. Every slice: `just check` passes, and
`tenant-reviewer` reports no gaps. `sql-reviewer` and `test-writer` are used where SQL or tests
change.

### 01 · Warm api and database connections

**Branch** `spec-09/01-warm-api` · **Depends on** this spec · **Issue** `#115`

- `infra/main.bicep`: `api` with `minReplicas: 1`, 0.25 vCPU / 0.5 GiB. Deployed by hand with
  `deploy_main`, after the baseline query has been saved.
- `db.py`: `connect_timeout` 10 s, `POOL_TIMEOUT_SECONDS` 12 s.
- Spec 06's scale row and rollout note.

**Verify**

- pytest:
  - after `pg_terminate_backend` of every pool connection, the next request succeeds, because
    the checkout check replaces the dead connection;
  - the pool is built with `connect_timeout` 10 and a 12 s wait;
  - with the app started and idle for 10 s, no `journey_api` backend starts a query or a
    transaction (`pg_stat_activity`; `xact_commit` counts the whole database, and late).
- By hand: the phone's first request after an hour of quiet answers in seconds; Neon's console
  shows the compute suspended within ~5 minutes of the last request (or `min_size=0` as in
  [Database connections](#database-connections-slice-01), then the same check).
- After 7 days: the query and the metrics against the three rules, and the outcome in the
  decision log.

### 02 · Drafts

**Branch** `spec-09/02-drafts` · **Depends on** 01 · **Issue** `#116`

- `web/src/lib/drafts.ts`, used by the forms in [Drafts](#drafts-slice-02); the study drafts move
  to it.
- `id` in `GET /api/auth/me` (`UserOut`), `just gen-client`, `acceptance.sh`'s expected body.

**Verify**

- Web tests:
  - each form's text survives a reload and a failed save;
  - a successful save removes the draft;
  - another user's draft is never offered, under the new keys or the old study keys;
  - an old study draft is moved only when its note or topic is opened;
  - the user id comes from the current `/me`, not from storage;
  - blocked or full storage does not break a form;
  - the old study draft keys are still read;
  - logout clears the user's drafts, study drafts included, after asking when there are any.
- pytest: `/me` answers with the user's id.

### 03 · Client ids

**Branch** `spec-09/03-client-ids` · **Depends on** 02 · **Issue** `#117`

- A migration for the functions in [Client ids](#client-ids-slice-03); the request models; the
  web app sends `crypto.randomUUID()` on each create; `just gen-client`.

**Verify**

- pytest, for each create:
  - the same id twice from the same user gives one row, and both answers carry it;
  - the second attempt with a different body changes nothing;
  - a replay after the validation would now fail (the metric or the topic archived, the
    tracker's start moved) still answers with the stored row;
  - a note's create id takes the create path, and `PUT` of an unknown note id inserts nothing;
  - another user's id gives 409 `id_taken`, and their row is unchanged and unseen;
  - an id that is not a UUID, and the nil UUID, give 422;
  - without an id, the server makes one.
- `acceptance.sh` passes unchanged.

### 04 · Waiting and retrying

**Branch** `spec-09/04-retry` · **Depends on** 03 · **Issue** `#118`

- The waiting state, the retry rules, the queue per record and the checks after a timeout, in
  `web/src/lib/`.

**Verify**

- Web tests:
  - a request that times out shows "Waking up the server…", polls health, and succeeds when
    health does;
  - after 90 s the error shows;
  - login is never retried;
  - two saves of one record arrive in order, and a superseded retry is never sent;
  - a `stale_note` after a timed-out save whose content matches counts as saved;
  - a 404 after a timed-out delete counts as done;
  - a new record's client id survives a reload, and a save after the reload sends the same id;
  - a delete drops the pending retries of that record's create.
- By hand, on the phone: with `api` scaled to zero once (`az containerapp update --min-replicas
  0`, then back), a save waits and succeeds without an error.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | The api takes ~40 s from cold and the app gives up at 15 s; how to fix it? | Keep the api warm (recommended); keep both warm; the app waits for the wake; warm api and waiting | **Warm api and waiting**, with: the api's size and exact idle cost reported first; idempotent writes with client ids; drafts in localStorage; connections validated on checkout with no keepalive; `web` not kept warm, its shell in a separate spec; the cold start's parts reported | This spec, and spec 10 |
| 2 | Both specs in one PR? Which size for the warm api? | One PR at today's size; test a smaller size first | **One PR; 0.25 vCPU / 0.5 GiB**, with a one-week check and rules for going back (memory above ~75 %, out-of-memory restarts, slower responses); `connect_timeout` 10 s; client ids on all creates, the same user's id answering with the existing row and another user's like any other conflict; client ids validated as UUIDs; a 409 after a timeout checked before an error; only the latest pending save per record; `min_size=0` and a small `max_size` if Neon does not sleep; slices in the order warm api, drafts, client ids, retry | Slices 01–04 as above |
| 3 | Drafts now hold journal, lapse, KPI and tracker text; what does logout do with them? (raised by the review of this spec) | Clear on logout (recommended); keep, as spec 07; keep study drafts, clear the rest | **Clear on logout**, study drafts included, after a warning when unsaved drafts exist | Study drafts too, which spec 07 left in place at logout; slice 02 |

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| `id` optional in the API, always sent by the web app | `acceptance.sh`, the CLI's seed and any older client keep working; the safety is in the app that retries |
| A replay answers as the first attempt did, even with a different body | The stored row is the truth; a second body with the same id is a client bug, not a request to change it |
| `entries/log` keeps no client id | It is already an upsert on the date |
| The api stays at 0.25 vCPU / 0.5 GiB after the check (slice 01, 2027-01-01) | No rule for going back was broken; the numbers are under [Warm api](#warm-api-slice-01). Logins were too few to judge |
| The pool waits 12 s | A 10 s connect must fit inside it, and the answer must still come before the app's 15 s |
| Login and logout are never retried automatically | Login counts against the limits; logout ends locally anyway |
| The replay is checked before the validations | Found by the review of this spec: a validation can change its answer between the attempt and its retry |
| A note's create id is sent to SQL as `new_id` | Found by the review: `study_note_save` reads `id` as "update this note" |
| A new record's client id is kept in its draft | Found by the review: an id made per attempt or per reload duplicates a create whose answer was lost |
| "Discard draft" makes a new client id too (slice 03, asked while planning it) | The discarded draft's record may have been stored with an answer that was lost: new text sent with the same id would get that record back, and the new text would be dropped |
| `/me` returns the user's id; old study drafts move only when opened | Found by the review: the web app had no user id, and a bulk move would hand drafts across accounts |
| No smaller image in this spec | The largest part of the cold start is Azure creating the container; with the api warm it no longer reaches the user |
| The retries live in the client's `fetch` (`web/src/lib/resilientFetch.ts`), not in each form (slice 04) | One place decides for every route, and a form cannot forget it |
| A newer save replaces an older one only on the same route, and only when it sets every field the older one set (slice 04) | A `PATCH` of one field, or a metric in a quick log, would otherwise drop the older one's other fields. Those are sent one after the other |
| A replaced save gets the newer save's answer (slice 04) | Its caller asked for the record to be saved, and the newer save holds all it had |
| Pending saves are dropped at logout, at a login (another tab's too) and at a 401 (slice 04) | The cookie may be another user's by then: a create sent again would be stored in their account |
| Before a save is sent again, or after another tab's login, `/me` is asked whose session it is; another user's drops the pending saves and loads the page again (slice 04) | Found by the review: another tab can change the cookie while a save waits, and its announcement can be late or missing |
| A create whose id was sent before, and whose stored row differs from the text, is stored as a record of its own (slice 04) | Found by the review: the replay answers with the old row, and the form would report the new text as saved and drop it. Updating the row instead could overwrite another record, or a newer edit. At worst there are two versions to choose from. The new id comes from the old one and the text, so sending it twice stores it once |
| The ids of creates that were sent are kept in `localStorage` until logout (slice 04) | A draft can be restored after a reload or in another tab. Only ids, no text |
| A one-tap lapse pressed again within 5 minutes of a failure is the same lapse, with its first time; later it is another one (slice 04) | Found by the review: with a new time the first one, stored with a lost answer, would count twice |
| Two lapses with one id are both stored, neither replacing the other (slice 04) | Found by the review: a lapse without a note offers no draft, so the form can reuse its id |
| Text typed while a draft is offered but not restored gets a client id of its own (slice 04) | Found by the review: it is another record, and with the draft's id it would replace the first one |
| The quick log and its entry share one queue (slice 04) | Found by the review: a waiting log would bring back an entry deleted meanwhile. While the first log of a day has no answer, its entry is not known: an edit or a delete of an unknown entry then waits behind the log, which it does not drop |
| A lapse's `PATCH` is not read again after a refusal (slice 04) | A lapse has no route or list to read it by its id alone. The error shows and the draft stays |
| A topic's move is retried too; a create without a client id is not (slice 04) | The move sets a place, so twice is the same as once. The create would be stored twice |
| Exports are not retried (slice 04) | They already wait 120 s, and the button is there to press again |
| A save that ends after its form is gone removes only the draft that form wrote (slice 04) | A save can now take over 90 s, and the user may be typing in a new form with the same draft key |
