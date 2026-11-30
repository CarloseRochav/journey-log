# Spec 02: Auth and tenancy

Phase 2 of [PLAN.md](../PLAN.md). Written 2026-11-29; every question and decision is in the [decision log](#decision-log).

## Goal

Every API call except health and login needs a session, logout ends that session on the server, and the isolation that every later table relies on exists and is tested before the first such table does.

## Out of scope

- Login rate limit, structured logging and error pages (phase 5).
- Public signup, changing a password over HTTP, password reset by email.
- Journal tables, metrics, seed data, TanStack Form (phase 3). This phase creates no tenant tables.
- Azure, Neon (phase 6).

## Design

### Tables: migration `0003_auth`

| Table | Columns |
| --- | --- |
| `app.users` | `id`, `email` (stored lowercase, unique), `password_hash`, `timezone` (IANA name), `created_at` |
| `app.sessions` | `id`, `user_id` (foreign key, `ON DELETE CASCADE`, indexed), `token_hash` (`bytea`, unique), `created_at`, `last_seen_at`, `expires_at` |

Neither has RLS: login must find a user before any tenant is known. `journey_api` has no grant on them; only the auth functions reach them.

### Functions

| Function | Does | `journey_api` may execute |
| --- | --- | --- |
| `current_user_id()` → `uuid` | The tenant, from the setting `app.user_id`; null when unset | no: policies run as the owner |
| `user_get_by_email(text)` → id, email, password_hash, timezone | Any letter case; no row for an unknown email | yes |
| `session_create(bytea)` → `timestamptz` | Creates a session for the current user, returns its expiry, deletes that user's expired sessions. Fails without a current user | yes |
| `session_get(bytea)` → id, email, timezone | The user of an unexpired session, or no row | yes |
| `session_delete(bytea)` → `void` | Deletes by token hash; an unknown hash is not an error | yes |
| `user_create(jsonb)` → `uuid` | Payload `email`, `password_hash`, `timezone`. Rejects an unknown time zone | no: CLI as `journey_owner` |
| `user_set_password(text, text)` → `boolean` | By email. Also deletes the user's sessions. False for an unknown email | no: CLI as `journey_owner` |

- No function takes a user id. Login sets `app.user_id` for its transaction after checking the password, then calls `session_create`.
- All but `current_user_id()` are `SECURITY DEFINER SET search_path = app, pg_temp`. `current_user_id()` runs as the caller and has no `SET`, so Postgres can inline it into policies.
- Sessions last 30 days and slide: `session_get` moves the expiry to 30 days from now when the session was last seen more than an hour ago, so it is `VOLATILE` but writes at most once an hour.
- Only the SHA-256 of a token is stored.

A migration runs the function files as they are at that moment, and a rebuild from zero runs today's files inside old migrations. So a file that a merged migration applies may only change in ways that still work at that point in the history; otherwise add a new file.

**Limits.** A login that verified the old password just before `set-password` commits can still create its session just after; running `set-password` again ends it. RLS protects against wrong filters and forgotten policies. The API sets `app.user_id` itself, so SQL injection could still impersonate a user.

### Tenant tables

`api/sql/templates/tenant_table.sql` holds the statements for a tenant table. Migrations copy the text instead of reading it, so a later change to the template does not rewrite history.

- `user_id uuid NOT NULL DEFAULT app.current_user_id()`, `ENABLE` and `FORCE ROW LEVEL SECURITY`, policy `tenant_isolation` with `USING` and `WITH CHECK`.
- `UNIQUE (user_id, id)`. Child tables carry `user_id` too and use composite foreign keys `(user_id, parent_id)`: foreign key checks bypass RLS, so a plain one could point at another user's row.
- Other unique constraints start with `user_id`, or they would reveal another user's values.

Catalog tests over schema `app`, so a forgotten rule breaks `just check`:

- Every table except `users` and `sessions` has `ENABLE`, `FORCE` and exactly one policy, the expected one.
- No function has a user id as an input.
- Every `SECURITY DEFINER` function has exactly `search_path = app, pg_temp`.
- Foreign keys between tenant tables pair `user_id` with `user_id`; unique indexes other than primary keys start with it.
- Everything in `app` belongs to `journey_owner`, and `public` holds only Alembic's table.
- `PUBLIC` can execute nothing, and what `journey_api` can execute equals an explicit list.

There are no tenant tables yet, so each check is also run against a deliberately wrong probe, or it would pass without testing anything. The `tenants` fixture gives tests two users and an `as_user` connection per user.

### API

| Route | Success | Failure |
| --- | --- | --- |
| `POST /api/auth/login` | 200, the user, and the cookie | 401 `{"detail": "invalid_credentials"}` |
| `POST /api/auth/logout` | 204, cookie removed, session deleted | 401 `{"detail": "not_authenticated"}` |
| `GET /api/auth/me` | 200, the user | 401 `{"detail": "not_authenticated"}` |

The user is `{"email", "timezone"}`. The 401 bodies are typed and declared, because the generated client throws only the body.

- Token: `secrets.token_urlsafe(32)`. Passwords: Argon2 through `pwdlib[argon2]`, in a thread so it does not block the event loop. An unknown email verifies against a dummy hash, so both failures look and take the same.
- Cookie `journey_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age` 400 days. It outlives the session, so the server alone decides expiry and a sliding session needs no new cookie. `Secure` follows `JOURNEY_COOKIE_SECURE`, true by default; Compose sets it to false for localhost.
- `current_user` gives its connection back before `get_conn` takes one. `get_conn` opens a transaction and sets `app.user_id` and `TimeZone` for it only.
- `get_conn` is used as `Depends(get_conn, scope="function")`. With the default scope FastAPI commits after the response is sent, and a failed commit would look like success.
- Protected routers depend on `current_user`. A test walks every route and expects 401 without a cookie, except for `get_health` and `login`.
- `get_conn` fails when a handler caught a database error without a savepoint: Postgres would answer the commit with a rollback, and psycopg does not raise.
- Login input has length limits and rejects NUL, which Postgres text cannot hold. A 422 does not repeat the input.

### CLI

`journey create-user <email> --timezone <name>` (default `Etc/UTC`) and `journey set-password <email>`. Both ask for the password twice, or read it from stdin when that is not a terminal; it is never an argument. 12 to 1024 characters, without control characters or line breaks; login (slice 03) uses the same maximum. They run as `journey_owner` in the `migrate` service, through `just create-user` and `just set-password`. The recipes refuse a terminal as input when the output is not one: Compose would then echo the typed password.

### Web

- `/login` and `/status` (the health page) are public. The pathless layout `_authed` holds `/`, with the user's email and a log-out button.
- The layout redirects to `/login` only on the typed 401. Any other failure shows an error with a retry, so an API that is down does not look like a logout.
- After login the app goes to the path in the `redirect` search parameter, only if it is a path on this site.
- Logout, and a 401 from any later call, clear the query cache. The session is also rechecked when the tab regains focus.
- A page that the browser restores from its back/forward cache is hidden, then reloaded, so logout holds there too.
- Login shows a 401 and a 422 as the same wrong email or password, and anything else as a failure to retry.

## Slices

One GitHub issue, one branch and one PR each, in order. Each depends on the one before.

### 01 · Auth schema, functions and tenancy guardrails

**Branch** `phase-2/01-schema-tenancy` · **Depends on** phase 1

- Migration `0003_auth`, table and function files, tenant table template, `tenants` fixture, catalog tests.

**Verify** (pytest, against the real database)

- The same email in another letter case, or an unknown time zone, is rejected.
- `session_create` fails without a current user. An expired session is not returned, and the next `session_create` deletes it.
- `session_get` extends a session last seen over an hour ago, and leaves a fresher one untouched.
- `session_delete` ends the session; `user_set_password` ends all sessions of that user and of nobody else.
- `journey_api` cannot read `users` or `sessions`, or execute `user_create`, `user_set_password` or `current_user_id`.
- `app.user_id` is gone after the transaction; without it, a tenant table shows no rows.
- On a probe table built from the template, another user's rows cannot be read, updated, deleted, inserted or referenced.
- Each catalog check passes on the schema and fails on its wrong probe.
- Removing `FORCE`, or `WITH CHECK`, from the template makes tests fail (both reverted).

### 02 · `create-user` and `set-password`

**Branch** `phase-2/02-cli` · **Depends on** 01

- `pwdlib[argon2]`, password hashing, `journey` CLI, `just` recipes, README.

**Verify**

- pytest: a created user's hash verifies; a duplicate email, unknown time zone, short password or mismatch exits non-zero with a message and no traceback.
- pytest: `set-password` changes the hash and ends the sessions; an unknown email exits non-zero.
- `just create-user` prompts without echo, and works with the password on stdin.

### 03 · Login, logout and the authenticated connection

**Branch** `phase-2/03-auth-api` · **Depends on** 02

- `auth/` package, `current_user`, `get_conn`, cookie setting, regenerated client.

**Verify**

- pytest: login, me and logout work; after logout the old cookie gets 401.
- pytest: a wrong password and an unknown email get the same response; NUL and oversized input get 422.
- pytest: cookie attributes, with `Secure` by default.
- pytest: every route but `get_health` and `login` answers 401 without a cookie, and with an expired or unknown one.
- pytest: `get_conn` sets the user and time zone, a later request on the same pooled connection does not see them, an error rolls back, and a commit that fails is not answered with success.

### 04 · Login page and protected layout

**Branch** `phase-2/04-login-page` · **Depends on** 03

- `/login`, `/status`, the `_authed` layout, log-out button.

**Verify**

- Without a session `/` goes to `/login` and back after logging in; a redirect to another site is ignored.
- A wrong password shows a message. With the API stopped, `/` shows the error page instead of `/login`.
- After logout, the back button does not show the protected page.
- `/status` works without login and shows ok, degraded and unreachable.

### 05 · Acceptance through nginx

**Branch** `phase-2/05-acceptance` · **Depends on** 04

- The CI job `acceptance` also starts `web-nginx`, creates a user and, through port 8080, logs in, calls `me`, loads a deep path, logs out and expects 401 with the old cookie. The steps from login on are in `.github/scripts/acceptance.sh`, which also runs against a local stack.
- A healthcheck for `web-nginx`.

**Verify**

- `acceptance` is green on the PR, and fails when logout does not delete the session (reverted before merge).
- By hand, in a browser through `just up-prod`: log in, refresh a deep route, log out.
- Neither role has `BYPASSRLS` (covered since phase 1 by `test_database.py`).

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | How far to go first? | Spec, issues and slice 01 (recommended); spec and issues only; all slices as stacked PRs | **Spec, issues and slice 01** | Later slices start after the one before is merged |
| 2 | How long does a session last? | 30 days sliding (recommended); 30 days fixed; 7 days sliding | **30 days sliding** | Any use within 30 days keeps you logged in; a 31-day gap logs you out. `session_get` writes, at most hourly |
| 3 | Add `set-password`? | Yes (recommended); `create-user` only | **Yes** | A forgotten password needs no manual SQL. Not in the original plan; added to PLAN.md |
| 4 | Where does the health page go? | Public `/status` (recommended); inside the protected home; on the login page | **Public `/status`** | "API down" and "not logged in" stay distinguishable |

The user approved the plan this spec is written from.

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| `session_create` reads `current_user_id()` | Keeps "no function takes a user id" without an exception for login |
| Commands run as `journey_owner`, no grants on their functions | Decided in spec 01: CLI-only functions stay out of the API role's reach |
| A copied template plus catalog tests, not a helper procedure | The isolation is visible in each migration's diff, and old migrations stay frozen |
| Cookie lives 400 days | Browsers cap it there; the server decides expiry |
| `Secure` on by default, off in Compose | Fails safe in production; Safari and some tools drop Secure cookies on `http://localhost` |
| Logout needs a session | Plan: unauthenticated calls get 401, except health. The page treats that 401 as logged out |
| A NUL or an oversized field is 422 | Otherwise a 500 from the driver |
| A 422 carries only `type`, `loc` and `msg`, in every route | FastAPI's default repeats the input, so a rejected password, and answers 500 when that is half a surrogate pair |
| `get_conn` fails after a swallowed database error | Otherwise the lost write is answered with success |
| The cookie is an OpenAPI security scheme | The documentation shows which routes need it, and the generated client has no cookie argument |
| The redirect is checked again after normalizing | `/.//host` is a path on this site that normalizes to `//host` |
| Calls time out after 15 s, health after 5 s | A proxy can hang for a minute when the API is gone; a cold start needs more than 5 s |
| Recheck the session on focus | A logout in another tab is noticed without a click. A recheck that fails otherwise leaves the page alone |
| Reload pages restored from the back/forward cache | The layout's check does not run for them. Without that cache they would be reloaded anyway |
| The header links to `/status` | It needs no login, and is where to look when the API is down |
| curl in CI, the browser by hand | A browser test framework is a large dependency for one flow |
| The old cookie is sent explicitly, not from a cookie jar | Logout empties the jar, so a live session would go unnoticed |
| The deep path's script must load as JavaScript | The SPA fallback answers a missing file with the page and 200 |
| `web-nginx` has a healthcheck | Without one `--wait` ends when the container runs, perhaps before nginx listens |
| The job no longer builds the prod web image on its own | Starting `web-nginx` builds the same target |
