# Spec 05: Hardening

Phase 5 of [PLAN.md](../PLAN.md). Written 2026-11-30; every question and decision is in the [decision log](#decision-log).

## Goal

`just check` covers every SQL function, you can export all your data, guessing a password is pointless, logs and errors are useful without revealing the journal, and the app has a dark theme.

## Out of scope

- Importing an export.
- A login limit per IP: it needs a trusted client IP, which Azure's ingress provides (phase 6, `#71`).
- Changing a password in the app; `just set-password` stays the way.
- A theme kept on the account, and a separate theme for the entry editor.
- Shipping logs elsewhere, metrics and alerts (phase 6). Neon, Azure Container Apps, Bicep, deploy workflow, Blob backups (phase 6).

## Design

### Function coverage

A catalog-driven test, `api/tests/test_function_coverage.py`:

- The cases are a list in the test, which it is parametrized over: pytest collects tests before `migrated_db` builds the database. Each function in schema `app` of the migrated database needs a cross-tenant case or a written exemption with its reason, such as `user_get_by_email` (runs before any tenant is known), `health_check` and triggers.
- One test compares the cases and exemptions with the functions in the database. The sets must be equal, so a new function without either, and a case left behind by a removed one, fail `just check`.
- A case calls the function as user B with user A's IDs, in the role that may execute it. It asserts the refusal (no row, false, an empty list or the expected code), that nothing of A's is in the result, and that a superuser's snapshot of A's rows is the same afterwards.
- A text check requires each function to be named in a test file other than this one. It is cheap and weak: it finds a forgotten function, not a poor test. A trigger function is matched through the tests of its trigger.

### Login rate limit

| Table | Columns | Migration |
| --- | --- | --- |
| `login_attempts` | `email_hash bytea` (primary key, SHA-256), `failed_at timestamptz[]` (at most 5, oldest first), `expires_at timestamptz` (indexed) | `0010` |

The table is outside tenant RLS, like `users` and `sessions`: login happens before any tenant is known. `journey_api` has no grant on it. It joins the named exclusions in `api/tests/catalog.py` and in `.claude/agents/tenant-reviewer.md`.

- **Key.** SHA-256 of `lower(btrim(email))`, computed in SQL only, so login and `user_set_password` agree. It keeps plain emails out of the table; it does not hide an email that someone guesses and hashes.
- **Limit.** 5 failures within 15 minutes, by the database clock. The 5th locks the email until 15 minutes after it. Refused attempts do not extend the lock.
- **Reset.** A successful login and `just set-password` both clear the failures. Open sessions are never affected.
- **One answer.** A wrong password, an unknown email and a locked email get the same 401 `invalid_credentials`, with the same headers, after one Argon2 verification.

The flow of `log_in` in `auth/service.py`:

1. In one transaction, which commits: `login_attempt_start(email)` and `user_get_by_email(email)`.
2. Without a connection, one verification: against the stored hash if the attempt is allowed and the user exists, else against `_DUMMY_HASH`.
3. On success, `session_create`, which also clears the failures.

### Export

`app.export_user_data()` returns one `jsonb` document and is the only source of every format:

- `schema_version` (`1`), `exported_at`, `timezone`.
- One array per tenant table, named like the table, with rows as `to_jsonb(row) - 'user_id'`: a column added later is included without a change. Rows have a stable order.
- Archived metrics and voided lapses are included. Of `users` only the time zone is; `password_hash`, `sessions` and `login_attempts` never are.

| Route | Answers |
| --- | --- |
| `GET /api/export/json` | The database's JSON text, unchanged, so a `numeric` keeps its digits. `journey-log-<date>.json` |
| `GET /api/export/csv` | A zip with one CSV per table and `daily.csv`. `journey-log-<date>.zip` |

Both set `Content-Disposition: attachment` and `Cache-Control: no-store`, and take the date in the user's time zone.

- `daily.csv` is pivoted in Python: one row per entry, with `Date`, `Title`, `Tags`, `Note` (the entry's body) and one column per metric key, archived metrics too. An empty cell is no value. The fixed headers are capitalized, so a metric key, which is always lowercase, cannot be the same.
- CSV files are UTF-8 with a BOM. A **text** cell, headers included, that starts with `=`, `+`, `-`, `@`, a tab or a CR gets a leading `'`. Number cells are written as they are, so a negative value stays a number.
- The document is parsed with `Decimal`, not `float`, before it becomes CSV.

### Structured logging

- JSON lines from the standard library, through uvicorn's `--log-config`, so uvicorn's own lines have the same format. No new dependency. Uvicorn's access log is off.
- A pure ASGI middleware writes one line per request: request ID, method, route template, status, duration and the user's UUID, which `current_user` and `log_in` set. An unmatched path has no template and is never logged raw. Successful health checks are not logged.
- **Never logged:** emails, bodies, query strings, cookies, and the message or detail of an exception.
- Exceptions are logged as type, SQLSTATE and stack frames (file, line, function), chained ones too. The formatter does this for every record, so a library's `logger.exception` is covered.
- A request to a locked email logs an event without the email or its hash.
- The request ID is nginx's `$request_id`, sent as `X-Request-ID`. The API accepts exactly 32 lowercase hex characters and makes its own otherwise. The response has it.
- nginx writes a JSON access log without path, query or referer, and its error log only from `crit`. The local Postgres runs with `log_error_verbosity=terse`.

### Error pages

| Case | Answer |
| --- | --- |
| An unexpected error | 500 `{"detail": "internal_error", "request_id": "…"}` |
| The database cannot be reached | 503 `{"detail": "unavailable", "request_id": "…"}` with `Retry-After` |
| The API cannot be reached, through nginx | 502 or 504 `{"detail": "unavailable"}`, as JSON |

- The middleware answers unexpected errors itself. Starlette's own handler raises the error again after answering, and uvicorn would print it.
- Only a psycopg `OperationalError` (which includes `PoolTimeout`) without a SQLSTATE, or with one of class `08` or `57P`, is 503. Other errors without a SQLSTATE are bugs, such as a missing parameter. The pool's timeout is 10 s: below the browser's 15 s, where psycopg's default of 30 s is above it.
- Web: a router-wide default error component tells apart an API that is down (Retry), a page whose script is gone after a deploy (Reload) and an unexpected error. It shows the request ID when there is one, and stays inside the layout, so navigation and logout still work. `isNotAuthenticated` keeps deciding what ends the session: an error is never a logout.

### App theme

- A control in the header of `__root.tsx`, so also on the login and status pages, with **System**, **Light** and **Dark**; System is the default. The choice is in `localStorage`, per browser. Other tabs follow through the `storage` event.
- Colors are semantic tokens (page, surface, text, muted, border, primary, danger, success, warning, chart) defined in `web/src/styles.css` through Tailwind's `@theme inline`, and replace the fixed color classes of the components. The light theme looks as before.
- `[data-theme="dark"]` and `[data-theme="light"]` set the values, also on an element inside a page of the other theme.
- **The entry editor stays light in both themes.** It is the `Text` box of the entry form, `TextAreaField` in `web/src/components/formFields.tsx`, which nothing else uses. Its label, the rest of the form and the read view of an entry follow the app.
- The hex colors of `SeriesChart.tsx` become the same variables. Chart colors are checked for contrast on both surfaces.
- A small blocking script file sets the theme before the first paint. It is a file, not inline, so a later Content-Security-Policy needs no exception for it.
- `color-scheme` follows the theme, so native date inputs, selects and scroll bars do too. System follows the operating system while the page is open.

### Functions

`SECURITY DEFINER SET search_path = app, pg_temp`, no user id, granted to `journey_api` unless marked **owner**.

| Function | Migration | Does |
| --- | --- | --- |
| `login_attempt_start(email)` | `0010` | Counts this attempt as a failure, then prunes expired rows. Returns false, and counts nothing, while the email is locked |
| `session_create(token_hash)` | `0010` | Also clears the failures of the current user's email |
| `user_set_password(email, password_hash)` **owner** | `0010` | Also clears the failures of the email |
| `export_user_data()` | `0011` | The document above, `STABLE`; fails without a current user |

### Rules that are easy to break

- **Count before verifying.** An atomic counter is not enough: if a failure is counted after the password is verified, parallel requests all pass the check first. `login_attempt_start` counts every attempt as a failure, in one `INSERT … ON CONFLICT DO UPDATE … WHERE … RETURNING`, and commits. No row returned means locked. An attempt that crashes stays counted.
- **Two logins must not wait for each other.** The count comes first and the pruning last, with `FOR UPDATE SKIP LOCKED`. Pruning first could delete the other login's expired row, and each count would then wait for the other: a deadlock, which `SKIP LOCKED` alone does not prevent.
- **`session_create` and old migrations.** Merged `0003` applies today's `session_create.sql`, before `login_attempts` exists. It becomes PL/pgSQL, which resolves the table when it runs; its signature and result stay the same. `0010` applies it and `user_set_password` again.
- **No function to clear any email.** Clearing is in `session_create`, through `app.current_user_id()`, so `journey_api` can clear only the user it acts as.
- **`users` has no RLS.** In `export_user_data` the condition on `app.current_user_id()` is the isolation of the time zone.
- **An error's text is data.** The `DETAIL` of a Postgres error quotes the failing row, and its message can quote a value. `%r` of a psycopg error, as in `health/service.py` today, logs both.
- **`text` does not cross the theme border.** An element with another `data-theme` inherits the computed color of its parent. The editor sets its own text color and `color-scheme`, or it would be light text on white.
- **`localStorage` can throw** when storage is blocked. Reading and writing are guarded; the theme is then System.

## Slices

One GitHub issue, one branch and one PR each, in order. Each depends on the one before.

### 01 · Function coverage

**Branch** `phase-5/01-function-coverage` · **Depends on** phase 4 · **Issue** `#63`

- `api/tests/test_function_coverage.py`, with a case or an exemption for every function of today, and the behavior tests it finds missing.

**Verify** (pytest, against the real database)

- Every function in schema `app` has a case or an exemption with a reason.
- A probe function without a case is found, and so is a case without a function.
- A probe function that ignores isolation fails its case.
- Each function is named in a behavior test; `entry_metrics_check` through its trigger.

### 02 · Login rate limit

**Branch** `phase-5/02-login-limit` · **Depends on** 01 · **Issue** `#64`

- Migration `0010`: `login_attempts`, `login_attempt_start`, changed `session_create` and `user_set_password`.
- `log_in`, the catalog exclusions, and the hint on the login page: after 5 failed attempts, login is locked for 15 minutes.

**Verify** (pytest, against the real database)

- After 5 failures the right password gets 401; 15 minutes after the 5th it works. Refused attempts do not extend the lock. Failures older than 15 minutes do not count.
- A successful login clears the failures, and so does `set-password`. An open session keeps working during a lock.
- An unknown email is locked the same way. Letter case and spaces around the email do not give more attempts.
- A wrong password, an unknown email and a locked email have the same status, body and headers, and one verification each.
- Of 20 concurrent attempts, 5 are verified against the stored hash.
- The table holds no plain email; expired rows are pruned; a locked row of another login does not make pruning wait, and concurrent logins of emails that all have expired rows do not deadlock.
- `journey_api` has no access to the table. A user's login clears no other user's failures.
- Schema rebuilds from zero, and upgrading from `0009` to `0010` keeps users and sessions.
- By hand: the login page shows the hint after a failure.

### 03 · App theme

**Branch** `phase-5/03-theme` · **Depends on** 02 · **Issue** `#65`

- Tokens, dark theme, the control in the header, the script before the first paint, chart colors, and the entry editor that stays light.
- `acceptance.sh` checks the first script of the page as the app's: from now on it checks the app's module script and the theme script, each.

**Verify**

- Vitest: each of the three choices; the choice persists; with storage blocked the theme is System and nothing throws; System follows a change of the operating system; another tab's choice is taken over.
- Vitest: the entry editor has `data-theme="light"`.
- Vitest: no fixed color class or hex color remains in `web/src` outside `styles.css` and the generated client.
- Text and chart colors have enough contrast in both themes (WCAG AA).
- By hand: every page in both themes; no flash of the other theme on a refresh; the editor is light and readable in the dark app; native inputs match.

### 04 · Export API

**Branch** `phase-5/04-export-api` · **Depends on** 03 · **Issue** `#66`

- Migration `0011`: `export_user_data`. Package `export/` with both routes, and the regenerated client.

**Verify** (pytest, against the real database)

- Catalog: every table of schema `app` with a `user_id` column is in the export; `sessions` is the one named exception. Every column but `user_id` is there.
- Archived metrics and voided lapses are in the export; no password hash, session or login attempt is.
- Another user's export has nothing of yours. Without a current user the function fails. Both routes answer 401 without a session.
- The JSON equals what the function returns, and a `numeric` with many digits keeps them in both formats.
- Each CSV starts with a BOM and reads back to the same values, line breaks and quotes included. Text cells that start with `=`, `+`, `-`, `@`, a tab or a CR are escaped, headers too; negative numbers are not.
- `daily.csv` has an empty cell for a missing value and `0` for a zero, and a column for an archived metric. Metrics with the keys `date`, `title`, `tags` and `note` have columns of their own.
- The file name has the date in the user's time zone; both responses have `no-store`.

### 05 · Export UI

**Branch** `phase-5/05-export-ui` · **Depends on** 04 · **Issue** `#67`

- `/settings/data`, linked in `_authed.tsx`, with a button for each format. It fetches a blob instead of following a link, so an error is shown and not saved as a file. Its timeout is longer than the usual 15 s.

**Verify**

- Vitest: the file has the name the API gave; an error shows a message and saves nothing; a 401 leads to the login page.
- By hand: both files download and open, `daily.csv` in a spreadsheet with accents intact, in both themes.

### 06 · Structured logging

**Branch** `phase-5/06-logging` · **Depends on** 05 · **Issue** `#68`

- Log configuration and formatter, request middleware, request ID, the nginx and Postgres settings, and `health/service.py` without the error's text.

**Verify**

- pytest: text planted in a body, a query, a cookie, an email and the detail of an SQL error is in no log line, also when the request fails with a 500 and when a library logs an exception.
- pytest: one JSON line per request with the fields above; the UUID is the session's user; an unmatched path is not in it; a successful health check writes none, a failed one does.
- pytest: a valid request ID is kept; a missing, long or malformed one is replaced; the response has it.
- By hand through `just up-prod`: a request's ID is the same in the nginx and API logs; with the API stopped, no log has the query string.

### 07 · Error pages

**Branch** `phase-5/07-error-pages` · **Depends on** 06 · **Issue** `#69`

- 500 and 503 bodies, the pool timeout, nginx's 502 and 504, and the web error component.

**Verify**

- pytest: an unexpected error is a 500 with the request ID of its log line and no other detail; expected errors (`JL409`, `JL422`) and validation are as before.
- pytest: with the database unreachable, a request gets 503 with `Retry-After` within 12 s; a query error of the server is not a 503, and neither is one psycopg raises itself, such as a missing parameter.
- Vitest: the three cases of the error component; the request ID is shown when there is one; an error inside a page leaves the navigation.
- By hand through `just up-prod`: stop the database, then the API; the page shows the error with a retry, does not log out, and works again after a retry.

### 08 · Acceptance through nginx

**Branch** `phase-5/08-acceptance` · **Depends on** 07 · **Issue** `#70`

- Extend `.github/scripts/acceptance.sh`, and the workflow with a third user, `ACCEPTANCE_LOCKED_EMAIL`.

**Verify**

- `acceptance` is green on the PR: both exports have the first user's entry, and the second user's have none of it; responses have a request ID; the app's script and the theme script are each served as JavaScript.
- The third user gets 401 with the right password after 5 failures, and 200 after `set-password`. The script passes when it runs again within 15 minutes.
- By hand through `just up-prod`: the theme on every page, after a refresh and before login; both downloads.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | Phase 5 has no spec and no issues; how far to go? | Spec and issues only (recommended); spec, issues and slice 01; the whole phase as stacked PRs | **Spec and issues only** | Slice `05-01` starts after `phase-5/spec` is merged |
| 2 | What is the login lock keyed on? | Email only (recommended); email and IP pair; email, plus an IP limit | **Email only**, with: failures counted atomically (`INSERT … ON CONFLICT DO UPDATE`) per normalized email, stored hashed; 5 failures in a 15-minute window by the DB clock; success resets; identical 401 for wrong password, unknown email and locked, with a dummy Argon2 verification; expired rows pruned; the table outside tenant RLS and reached only through `app.*` functions; `set-password` clears the lock; tests for the lock, the reset, the unknown email and concurrent attempts | Someone who knows your email can block new logins, never open sessions. A per-IP limit is an issue of phase 6 |
| 3 | Which format does the export have? | JSON and a CSV zip (recommended); JSON and one wide CSV; JSON, CSV zip and wide CSV | **JSON, CSV zip and wide CSV**, with: one `app.export_user_data()` returning `jsonb` as the single source; `schema_version`, `exported_at` and `timezone`; `daily.csv` pivoted in Python with metric keys as columns plus the note, empty meaning no value; archived metrics and voided lapses in, password hashes and sessions never; cells starting with `=`, `+`, `-`, `@` escaped; UTF-8 with BOM; a test that fails if a `user_id` table is missing | Complete in both formats, and easy to open in a spreadsheet |
| 4 | What do logs say about who made a request? | User UUID (recommended); no user at all | **User UUID** | A failure can be traced to an account without naming a person |
| 5 | Added by the user when reviewing the plan | — | **A theme toggle for the app**, not for the text editor | Slice 03, before the other UI slices, so their pages start on tokens |
| 6 | What happens to the entry editor in the dark app? | Dark with the app (recommended); entry editor stays light | **Entry editor stays light** | `TextAreaField` carries the light theme |
| 7 | Which choices does the toggle have, and where are they kept? | System/Light/Dark in the browser (recommended); Light/Dark in the browser; System/Light/Dark on the account | **System/Light/Dark in the browser** | Works on the login page, without a migration; each device has its own choice |

The user approved the plan this spec is written from.

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| Function coverage is the first slice | The functions of the later slices fall under it |
| Counting comes before pruning, in one function | The other order can deadlock (found by the review of this spec) |
| An attempt is counted before its password is verified | Counting afterwards lets parallel requests pass, whatever the counter |
| The window slides (the times of up to 5 failures) | A fixed window would allow 9 attempts around its edge |
| The login page always shows the hint | The response cannot say which case it is |
| `Note` in `daily.csv` is the entry's body, beside `Title` and `Tags` | Entries have no column called note |
| Only text cells are escaped; a tab and a CR count too | Escaping a negative number would make it text in a spreadsheet, and a number cannot be a formula; a tab or CR can come before one |
| The JSON export is the database's text | A `float` would round a `numeric` |
| Exceptions are logged without their message | It can quote a row of the journal |
| nginx logs no path and only critical errors | Its error lines quote the whole request, query included |
| 503 only for errors of the connection | A wrong query must not look like an outage that a retry fixes |
| Theme tokens instead of `dark:` variants | One place for the colors, and the editor can have the other theme |
