# Spec 06: Production

Phase 6 of [PLAN.md](../PLAN.md). Written 2026-12-02; every question and decision is in the [decision log](#decision-log).

## Goal

The journal runs on Neon and Azure Container Apps, reachable from your phone over HTTPS at the default `*.azurecontainerapps.io` URL. Before any real data reaches production, it is backed up every night, every backup is proven to restore, and every production migration is preceded by a backup that must succeed.

## Out of scope

- A custom domain. The default URL serves HTTPS with a managed certificate; a domain can be bound later without changing the app.
- Key Vault. Container Apps secrets and GitHub environment secrets are enough for one person.
- Shipping logs elsewhere, metrics dashboards and alerts beyond the backup monitor.
- A database branch per pull request on Neon.
- Point-in-time restore through Neon's history: useful, but the plan does not depend on it. The way back is the dump.
- Restoring automatically into production. Recovery is a documented manual procedure ([RECOVERY.md](../RECOVERY.md), slice 01).

## Design

### Roles

| Role | Attributes | Grants | Used by |
| --- | --- | --- | --- |
| `journey_owner` | `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` | Owns schema `app` | Alembic (`just release-migrate`) |
| `journey_api` | the same | `CONNECT`, `USAGE` on `app`, `EXECUTE` on granted functions | The `api` app |
| `journey_backup` | `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS` | `CONNECT`, `pg_read_all_data` | `just backup`, the nightly dump |

- `api/bootstrap/00_roles.sh` creates all three, as it does locally. The password of the new role comes from `JOURNEY_BACKUP_PASSWORD`.
- A new variable, `JOURNEY_DATABASES`, lists the databases the script creates and grants `CONNECT` on. Its default is `journey journey_test`; on Neon it is `journey`.
- `BYPASSRLS` is what lets `pg_dump` read rows under `FORCE ROW LEVEL SECURITY`: without it, `pg_dump`'s `row_security = off` makes the dump fail. `pg_read_all_data` grants `SELECT` on every table and `USAGE` on every schema, now and later, so new tables are covered without a grant.
- **No `EXECUTE`.** `0001_baseline` revokes `EXECUTE` on the owner's functions from `PUBLIC` through default privileges, so `journey_backup` cannot call any `app.*` function. A test keeps it that way.
- **No writes.** `pg_read_all_data` grants no write privilege, and the role has no other grant.

**`journey_restore`** exists only during a restore. The bootstrap creates it when `JOURNEY_RESTORE_PASSWORD` is set: `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS`, a member of `journey_owner`. That way it can load rows under `FORCE` RLS and apply the dump's `OWNER TO journey_owner`, grants and default privileges. The throwaway server of the restore test creates it every time. A recovery on Neon creates it, restores, then drops it (`REASSIGN OWNED BY journey_restore TO journey_owner; DROP ROLE journey_restore`). The nightly role rules fail if it exists in production.

**Neon.** You create the project on Postgres 17, in the region closest to the Container Apps environment. Then you run the bootstrap against the **direct** URL, as the project's owner role, with `PG*` variables and `JOURNEY_DATABASES=journey`. Three things are checked there and written into the slice's PR:

1. `journey_backup` is accepted with `BYPASSRLS` and `pg_read_all_data`. A temporary `journey_restore` is accepted with `BYPASSRLS` and membership of `journey_owner`, and is dropped again.
2. `journey_owner` and `journey_api` have no `BYPASSRLS` (`pg_roles`).
3. `unaccent` is in `pg_available_extensions` (for phase 7).

If Neon refuses `BYPASSRLS` for a role it lets you create, the slice stops and the design comes back to you. Granting the dump role a policy of its own on every table would be a design change, not a workaround.

### Backup tooling

A small image, `api/backup/Dockerfile`: `postgres:17` with `gnupg`. Its client tools match the server's major version. It holds:

| File | Does |
| --- | --- |
| `backup.sh` | Dump, manifest, archive, encrypt |
| `restore-test.sh` | Restore into a throwaway server and check it |
| `restore.sh` | The same restore into a real, empty database: the recovery (`just restore`) |
| `checks.sh` | `checks.sql` against a live database (`just db-checks`) |
| `manifest.sql` | The manifest query, run by both scripts |
| `checks.sql` | Structural checks after a restore |

It is the Compose service `backup`, under the `tools` profile. The justfile runs it with `docker compose run`. The scripts take every secret from the environment, never as an argument, and never print it. No step runs with `set -x`.

#### `just backup [prefix]`

`prefix` is `nightly` (the default) or `pre-migration`.

1. **One snapshot.** As `journey_backup`, open a `REPEATABLE READ READ ONLY` transaction and call `pg_export_snapshot()`. Both the manifest and `pg_dump --snapshot=<id>` read that snapshot, so the manifest describes exactly the rows in the dump, even if someone writes during the backup. This needs the **direct** URL, not the pooler.
2. **Manifest** (`manifest.jsonl`, one JSON object per line), from `manifest.sql`:
   - the Alembic revision;
   - for every table in schema `app`, its row count, the row count per `user_id` for tables that have one, and an md5 over its rows (`md5(string_agg(r, E'\n' ORDER BY r COLLATE "C"))`, `r` being the row's text).
   - Generated columns are excluded from the md5: Postgres computes them again on restore (phase 7's `search`).
   - The text form must not depend on the server: `manifest.sql` first sets `TimeZone = 'UTC'`, `DateStyle = 'ISO, YMD'`, `IntervalStyle = 'postgres'`, `extra_float_digits = 1` and `bytea_output = 'hex'` (`SET LOCAL`), and orders rows by their own text in the `C` collation. Neon and the throwaway container then give the same md5 for the same rows.
3. **Dump.** `pg_dump --format=plain --quote-all-identifiers` of the database, without `--no-owner` or `--no-privileges`: owners and grants are in the dump, so a restore gives the same privileges. Extensions are left out (`--exclude-extension='*'`; the bootstrap creates every extension the app needs, such as phase 7's `unaccent`): the bootstrap creates them before every restore, and a dumped `COMMENT ON EXTENSION` needs the extension's owner, which the restore role is not.
4. **Archive.** `tar` of `dump.sql` and `manifest.jsonl` | `gzip` | `gpg --batch --symmetric --cipher-algo AES256 --passphrase-fd 5`. The passphrase comes from `JOURNEY_BACKUP_PASSPHRASE` on file descriptor 5, never on the command line.
5. **Name.**
   - nightly: `backups/nightly/journey-<UTC yyyymmddThhmmssZ>.tar.gz.gpg`
   - pre-migration: `backups/pre-migration/journey-<ts>-from-<revision>.tar.gz.gpg`
   - `backups/` is gitignored.
6. **Upload**, only when `JOURNEY_BACKUP_BLOB_URL` (the container's URL) is set: `az storage blob upload --auth-mode login --overwrite false` to `<prefix>/<name>`, run on the host, which has `az` after `azure/login`. A failed upload fails the recipe.

Every step runs under `set -euo pipefail`. A failure anywhere exits non-zero and leaves no file under `backups/` (a partial file is removed on exit).

#### `just restore-test <file>`

1. Start a throwaway container of the backup image (`postgres:17`): `--rm`, no volume, `--network none`. The archive comes in on stdin, so its file mode never matters. The script starts a server of its own on a socket (`initdb`, `pg_ctl`) and runs the same bootstrap in it with random passwords.
2. Decrypt, unpack, and restore `dump.sql` with `psql --set ON_ERROR_STOP=1` as **`journey_restore`**, into the empty `journey` database that `journey_owner` owns: the same role and steps as a recovery on Neon, which has no superuser. `journey_owner` alone cannot restore: it is `NOBYPASSRLS`, the tables are `FORCE ROW LEVEL SECURITY`, and the dump sets `row_security = off`, so loading the first tenant row would fail. A wrong passphrase, a truncated file or a changed byte fails here, through gpg's integrity check (MDC). A statement the owner cannot run, such as a grant to a role that only Neon has, fails here too, so it is found by the nightly test and not during a recovery.
3. Finish as a recovery does: `REASSIGN OWNED BY journey_restore TO journey_owner` as `journey_restore` itself (Neon's admin role need not hold the owner's privileges), then `DROP ROLE journey_restore`. If anything stops the drop, the test fails.
4. Compute `manifest.sql` on the restored database **as `journey_backup`**, the role `backup.sh` used, and compare it with the archive's `manifest.jsonl`. Any difference fails, with the table named, never its rows.
5. `checks.sql`, including the role rules, so `journey_restore` must be gone here too:
   - the rules of `api/tests/catalog.py`, with the same exclusion list (`users`, `sessions`, `login_attempts`, and `login_ip_attempts` from slice 04) and the same predicates: every other `app` table has RLS enabled and forced and exactly the `tenant_isolation` policy; `journey_api` has no privilege on any `app` table; no function is executable by `PUBLIC`; every `SECURITY DEFINER` function sets `search_path`; `journey_owner` owns every object;
   - the role rules below.

   The catalog rules live in one place: `api/backup/checks.sql` is the source, and `catalog.py` runs the same file, so the test and the restore check cannot drift apart.

   **Role rules**, run after every restore and against production every night:
   - `journey_owner` and `journey_api` have no `BYPASSRLS`, `SUPERUSER`, `CREATEROLE` or `CREATEDB`, and are members of no role;
   - `journey_backup` has no attribute but `LOGIN` and `BYPASSRLS`, and its only membership is `pg_read_all_data`;
   - `journey_backup` has no `INSERT`, `UPDATE`, `DELETE` or `TRUNCATE` on any `app` table and no `EXECUTE` on any `app` function.
   - `journey_restore` does not exist (in production, and in the throwaway server after step 3).
6. Remove the container, also on failure (`trap`).

The script prints one line per table (name, rows, `ok`) and nothing else from the data.

#### `just release-migrate`

The only way a production migration runs:

1. `just backup pre-migration`, with upload when `JOURNEY_BACKUP_BLOB_URL` is set.
2. Only if 1 succeeded: `alembic upgrade head` in the `migrate` image, with `JOURNEY_MIGRATION_DATABASE_URL`.

The recipe runs under `set -euo pipefail`. It runs the backup even when no migration is pending: a dump costs seconds, and knowing whether one is pending would need Alembic's connection before the backup. `deploy.yml` (slice 03) calls this recipe and never `alembic` directly.

### Storage

`infra/backup.bicep`, deployed by hand once with `az deployment group create` into its own resource group, `rg-journey-backup`. The resource group has a `CanNotDelete` lock, so deleting the app's resource group never takes the backups with it.

| Piece | Setting |
| --- | --- |
| Storage account | StorageV2, Standard LRS, `allowBlobPublicAccess: false`, `allowSharedKeyAccess: false` (Entra ID only), TLS 1.2, HTTPS only |
| Container | `backups`, private |
| Soft delete | Blobs 7 days, containers 7 days |
| Immutability | A time-based retention policy on the container, **7 days, unlocked**: a blob cannot be changed or deleted for 7 days, not even by the workflow's identity. Unlocked, so you can shorten or remove it |
| Lifecycle rules | Deletes blobs by prefix after: `nightly/` 8 days, `weekly/` 35 days, `monthly/` 400 days, `pre-migration/` 60 days |
| Identity | A user-assigned managed identity with federated credentials for `repo:CarloseRochav@78558271/journey-log@1476204471:environment:backup` (and, from slice 03, `:environment:deploy`): GitHub's immutable subject, with the owner and repository IDs |
| Role | Storage Blob Data Contributor, **scoped to the container**, for that identity only |

Every lifecycle rule is longer than the immutability window, so no rule deletes a locked blob.

### Nightly workflow

`.github/workflows/backup.yml`:

- `on: schedule` (every day at 03:17 UTC, off the hour to avoid queue peaks) and `workflow_dispatch`.
- `environment: backup`, a protected environment limited to the `main` branch. Its secrets:
  - `JOURNEY_BACKUP_DATABASE_URL`: Neon's **direct** URL for `journey_backup`, **without** the password, which an argument of `psql` or `pg_dump` would show in the process list
  - `JOURNEY_BACKUP_DB_PASSWORD`: its password, passed as `PGPASSWORD`
  - `JOURNEY_BACKUP_PASSPHRASE`
  - `JOURNEY_BACKUP_PING_URL`
- Its variables: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `JOURNEY_BACKUP_BLOB_URL`.
- `permissions: { id-token: write, contents: read }`. Every action pinned by commit SHA, with the version in a comment.
- `concurrency: backup`, never cancelled in progress.

Steps:

1. `actions/checkout`, then `azure/login` through OIDC.
2. The role rules of `checks.sql` against production: attributes, memberships, and `journey_backup`'s missing write and `EXECUTE` privileges. A `GRANT journey_owner TO journey_backup`, or a membership added in Neon's console, fails the night.
3. `just backup nightly`, with upload.
4. On Sundays, the same file uploaded again to `weekly/`; on the 1st, to `monthly/`.
5. Download the uploaded blob again into a clean folder, and run `just restore-test` on that copy, so the test covers what is stored, not the local file.
6. Success: `curl` the ping URL. Failure (`if: failure()`): `curl` its `/fail` URL.

**Never** `actions/upload-artifact`: a dump leaves the runner only to Blob. Logs say file names and sizes, never row data.

The ping goes to a dead-man's-switch monitor (healthchecks.io's free plan, or any service with the same model). It alerts you by email when no success arrives within 26 hours, which also covers GitHub disabling scheduled workflows after 60 days without activity in the repository. The ping URL is a secret; the request carries no data.

The same `just backup` and `just restore-test` can later run in a Container Apps job, with no change to the scripts.

### Container Apps

`infra/main.bicep` (slice 02), into the resource group `rg-journey`:

| Piece | Setting |
| --- | --- |
| Environment | Consumption plan, with a Log Analytics workspace (30 days) |
| `web` | `ghcr.io/carloserochav/journey-web:<sha>`, external ingress on port 80, HTTPS only, `API_UPSTREAM` the internal FQDN of `api` |
| `api` | `ghcr.io/carloserochav/journey-api:<sha>`, **internal** ingress on port 8000, `JOURNEY_DATABASE_URL` (Neon **pooled** URL, as `journey_api`) as a secret |
| Scale | max 1 for both; min 0 for `web`, min 1 for `api` since [spec 09](09-cold-start.md) |
| Images | Public GHCR packages, so no registry credential is stored |
| URL | The default `https://web.<env>.<region>.azurecontainerapps.io` |

- The API already sets `prepare_threshold=None` (`db.py`, `cli.py`), as the pooler requires. Cookies are `Secure` by default; only Compose turns that off.
- Health probes use `/api/health`, with a startup probe long enough for Neon to wake.

### Deploy workflow

`.github/workflows/deploy.yml` (slice 03), on push to `main`, after `CI` succeeds (`workflow_run`), in a protected `deploy` environment:

1. Build and push both images to GHCR, tagged by the commit SHA.
2. `azure/login` through OIDC (the `deploy` federated credential).
3. `just release-migrate` with the production owner URL (direct) and the backup settings. If it fails, the workflow stops: no image is rolled out over an unmigrated database.
4. `az containerapp update` for `api`, then `web`, with the new tag.
5. A smoke check: `GET /api/health` through the public URL answers `{"status": "ok", "db": "ok"}`.

The `deploy` environment holds a second copy of `JOURNEY_BACKUP_PASSPHRASE` and a backup URL. Its federated credential reaches only the backup container, like the nightly one.

Updating the apps needs a second identity, `id-journey-deploy` (`infra/deploy.bicep`), with Container Apps Contributor on `api`, `web` and their environment only: the workflow signs in as the backup identity for step 3, then as this one for steps 4 and 5.

### Login limit per IP

From `#71`. Login is already limited per email (phase 5). A looser limit per client IP stops one client from trying many emails.

- **The client IP.** Container Apps' ingress (Envoy) appends the address it received the connection from to `X-Forwarded-For`. That last entry is the only one a client cannot forge. nginx takes it with `real_ip_header X-Forwarded-For`, `real_ip_recursive off` (only the last entry, never one before it) and `set_real_ip_from ${API_REAL_IP_FROM}`, and sends it as `X-Client-IP`, replacing any value the client sent. The API reads `X-Client-IP` only, and is reachable only through nginx (internal ingress).
- **Whose `X-Forwarded-For` is trusted.** The environment has no VNet, so its internal range is Azure's and undocumented: `API_REAL_IP_FROM` is `0.0.0.0/0`, in Bicep and in Compose. This rests on one invariant: **web is reachable only through the environment's HTTP ingress, which sets the rightmost entry.** Revisit it if a CDN or Front Door is put in front of the apps (the rightmost entry is then theirs), or if a VNet is added (trust its infrastructure subnet instead).
- **The key.** IPv4 as it is; an IPv4-mapped IPv6 address (`::ffff:a.b.c.d`) as its IPv4; any other IPv6 address as its /64, since one client usually holds a whole /64. Parsed with `ipaddress`, never by cutting strings. A value that is not an address goes to one fixed bucket, so it is limited too.
- **Table** `login_ip_attempts`, shaped like `login_attempts`: `ip_hash bytea` (primary key, the HMAC-SHA256 of the key), `failed_at timestamptz[]` with a `CHECK` of at most 20 entries, `expires_at timestamptz` (indexed). Expired rows are deleted by the same function that counts (`app.login_ip_attempt_start(bytea)`), as `login_attempt_start` does. Outside tenant RLS, like `login_attempts`, and named in the same exclusions.
- **The hash is keyed.** A plain SHA-256 of an IPv4 address is reversed by trying all of them, so the API computes an HMAC with `JOURNEY_LOGIN_IP_KEY`, which the database and its dumps never hold. The setting is required, at least 32 bytes; Compose and the tests use a `dev-only-` key, which the API refuses to start with in Container Apps (`CONTAINER_APP_NAME` set). Pruning keeps only the last 15 minutes as well.
- **Limit.** **20 failures within 15 minutes** per address, by the database clock. Counted in the same transaction as the email's, first, before the password is verified: every login takes the address's row, then the email's. A locked address counts nothing against the email. Success does not clear the address's failures, so a valid login cannot hide a guessing run.
- **One answer.** A locked address gets the same 401 `invalid_credentials`, after the same one Argon2 verification. The log line (`login_ip_locked`) says that an address lock refused it, never the address or its hash. nginx's access log has a `peer` field, `$realip_remote_addr`: the ingress (or Docker's gateway), never the client.
- **Fails closed in production.** A setting, `JOURNEY_REQUIRE_CLIENT_IP` (true by default and in the Container Apps `api`, false in Compose), decides what a missing or empty `X-Client-IP` means: in production, a login without it is refused with 503 and logged (`client_ip_missing`), so an nginx regression cannot turn the limit off silently; locally, the IP limit does not apply. A test proves that a client's own `X-Forwarded-For` never counts.
- **Rollout.** `main.bicep` is deployed by hand, the images on each push to `main`. The key and the settings go in first (infra/README.md); `deploy.yml` refuses to update the apps while they lack them, and after the smoke check it waits for both new revisions to be running and healthy. The `api` kept `minReplicas` 0 until [spec 09](09-cold-start.md) (now 1): scaled to zero, a revision that crashes on start would still go live, which the check before the update prevents for missing settings, and the check after it reports for the rest.

### Rules that are easy to break

- **The dump role must not be able to write or execute.** `pg_read_all_data` is safe; a later grant, a role membership or a `GRANT ... TO PUBLIC` is not. The catalog test fails locally and the nightly role rules fail in production if `journey_backup` gains any of them.
- **A manifest from another moment is a false alarm.** The dump and the manifest read one exported snapshot, or a write between them fails the restore test.
- **The pooler cannot export a snapshot.** Backup and migrations use the direct URL; only the `api` app uses the pooled one.
- **A passphrase in an argument is in the process list and maybe the log.** It is passed on a file descriptor, from an environment secret.
- **A dump is personal data.** It never becomes a workflow artifact, never goes into the repo, and is deleted from the runner when the job ends.
- **Immutability shorter than every lifecycle rule.** Otherwise a rule tries to delete a blob that cannot be deleted yet.
- **A backup that fails must stop the migration.** `release-migrate` runs Alembic only after the backup's exit code is 0; the test covers both cases.
- **`X-Forwarded-For` as the client sent it is not an address.** Only the entry Envoy appended counts, and nginx replaces the header the API reads.

## Slices

One GitHub issue, one branch and one PR each, in order. Each depends on the one before. Every slice: `just check` passes and `tenant-reviewer` reports no gaps; `sql-reviewer` and `test-writer` are used where SQL or tests change.

### 01 · Backup and disaster recovery

**Branch** `phase-6/01-backup` · **Depends on** this spec · **Issue** `#83`

- The `journey_backup` role and `JOURNEY_DATABASES` in the bootstrap; `JOURNEY_BACKUP_PASSWORD` and a test URL for the role in Compose.
- A catalog rule: every `app` table is readable by `journey_backup`, which has no write privilege on any table and no `EXECUTE` on any function. `.claude/agents/tenant-reviewer.md` gets the same rule.
- `api/backup/`, and the recipes `just backup`, `just restore-test`, `just release-migrate`, `just restore` and `just db-checks`. `backups/` is gitignored.
- `.github/scripts/backup-test.sh` and a CI job `backup` that runs it.
- `.github/workflows/backup.yml`, `infra/backup.bicep`, `infra/README.md` (the one-time setup), `docs/RECOVERY.md`.
- The Neon project and its roles (by you, with the checks in [Roles](#roles)).

`docs/RECOVERY.md` covers:

- where the dumps are, their retention, and where the passphrase is kept;
- restoring into a new Neon project or branch, step by step, with the backup image;
- pointing the `api` app at the restored database;
- checking the result (the restore test's checks, `/api/health`, a known entry).

**Verify**

- pytest: `journey_backup` reads every row of every tenant table, for two users; `INSERT`, `UPDATE`, `DELETE` and `TRUNCATE` on each are refused; it cannot execute any `app` function; it has `BYPASSRLS` and no other powerful attribute. The role rules fail after `GRANT journey_owner TO journey_backup`. `catalog.py` runs `checks.sql`. The bootstrap still runs twice.
- `backup-test.sh`, locally and in the `backup` CI job, on a stack with two users' data:
  - `just backup`, then `just restore-test`, passes;
  - a flipped byte in the file, and a truncated file, fail;
  - an archive whose dump has one row changed, re-encrypted with the right passphrase, fails on the manifest;
  - the restored manifest has the archive's non-zero row counts, so a restore that reads no rows cannot pass;
  - on a database with an extension the bootstrap creates, the dump restores as `journey_restore`, and `journey_restore` is dropped afterwards;
  - `just release-migrate` with a backup that fails (a wrong password) exits non-zero, does not invoke Alembic, and leaves `alembic_version` as it was; with a working backup, the file is under `backups/pre-migration/`, named with the revision, before the upgrade runs.
- By hand:
  - on Neon, the three checks in [Roles](#roles);
  - `backup.yml` run with `workflow_dispatch` is green, the blob is in `nightly/`, and the monitor received the ping;
  - the RECOVERY.md procedure, followed once into a new Neon branch, gives a database the restore test's checks accept.

The deploy workflow's use of `just release-migrate` is verified in slice 03.

### 02 · Container Apps with Bicep

**Branch** `phase-6/02-container-apps` · **Depends on** 01 · **Issue** `#91`

- `infra/main.bicep`: the environment, Log Analytics, the two apps, secrets and probes, as in [Container Apps](#container-apps). `infra/README.md` with the one-time commands.
- Both images build from the existing Dockerfiles; the web image's `prod` target is the one deployed.

**Verify**

- `az bicep build` passes in CI (a step of `check` or a job of its own); `az deployment group what-if` shows the expected resources.
- By hand: with images pushed from your machine once, the default URL serves the login page over HTTPS, and `/api/health` answers `ok` through it. The `api` app has no public URL.

### 03 · Deploy workflow

**Branch** `phase-6/03-deploy` · **Depends on** 02 · **Issue** `#92`

- `.github/workflows/deploy.yml`, as in [Deploy workflow](#deploy-workflow); the `deploy` environment and its federated credential.

**Verify**

- `deploy.yml` runs `just release-migrate` before updating the apps, and contains no other call to `alembic`.
- If `just release-migrate` fails (tried once by hand with a wrong passphrase), the workflow stops and neither app is updated.
- Pushing to `main` builds, backs up into `pre-migration/`, migrates, deploys, and the smoke check passes.

### 04 · Login limit per IP

**Branch** `phase-6/04-ip-limit` · **Depends on** 03 · **Issue** `#71`

- Migration: `login_ip_attempts` and the changes to the login functions; nginx's `real_ip` settings and `X-Client-IP`; the API reading it.

**Verify**

- pytest: the 21st failure from one IP within 15 minutes is refused with the same 401 as a wrong password, whatever the email; a success does not clear the IP's failures; concurrent attempts are counted atomically; expired rows are pruned and the array never exceeds 20; without `X-Client-IP`, no IP limit applies when it is not required, and a login is refused when it is.
- pytest: a client's own `X-Forwarded-For` never reaches the count; no log line has the address or its hash.
- By hand in production: `X-Client-IP` in a test request equals your phone's public address. (Compared as the HMAC, with the script in infra/README.md: no address is logged.)
- CI (`client-ip-test.sh`, through nginx): 20 failures whose `X-Forwarded-For` rotates every entry but the last lock that last address, a right password from it gets 401, and one from another last address gets 200; the database then holds exactly two counts.

### 05 · Production acceptance

**Branch** `phase-6/05-acceptance` · **Depends on** 04 · **Issue** `#93`

- `.github/scripts/acceptance.sh` runs against the production URL with dedicated test accounts. It is run by hand, never on a schedule, and its accounts and their data are removed afterwards with `journey delete-user` (decision 7). The procedure is in infra/README.md.
- `journey delete-user <email>` (`just delete-user`): `app.user_delete(text)` in migration `0019`, CLI only, with no grant. It deletes the user, every row of theirs through the foreign keys' `ON DELETE CASCADE`, and the email's login failures. The email must be typed again, or given on stdin.
- The script waits for `/api/health` (the apps scale to zero and Neon sleeps). Off localhost it refuses to start without `JOURNEY_MIGRATION_DATABASE_URL`, so `set-password` cannot reach the local database by mistake.

**Verify**

- The acceptance script passes against production.
- From your phone over HTTPS: log in, log today's entry, see the dashboard, log out.
- Last night's dump, downloaded from Blob, passes `just restore-test`.
- Phase 7's slice 01 (`#84`) can start.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | Issue `#83` points at spec 06, which does not exist; how to start? | Spec 06 PR, then `#83` (recommended); backup spec and code in one PR; spec 06 PR only | **Spec 06 PR, then `#83`** | Slice 01 starts after `phase-6/spec` is merged; the phase's other issues are created with the spec |
| 2 | How is the nightly dump encrypted? | age with a public key (recommended); gpg with a passphrase | **gpg, symmetric passphrase**, AES256 | The workflow holds the passphrase, so it can test every restore itself; anyone holding the environment secret can read dumps. The passphrase is kept in your encrypted vault too, from which it is piped into GitHub |
| 3 | Where does the nightly dump run, and how is the storage created? | GitHub Actions cron and Bicep (recommended); cron with storage made by hand; a Container Apps job | **GitHub Actions cron and Bicep**, with: uploads only to Blob, never artifacts; a protected `backup` environment limited to `main`, the DB URL an environment secret, no verbose logging; a success ping to a dead-man's-switch monitor (scheduled workflows are disabled after 60 days of repository inactivity); the storage account in its own resource group with a `CanNotDelete` lock, a private container, soft delete, an unlocked time-based immutability window of at most 7 days, lifecycle rules (daily 8 days, weekly 35 days, monthly 400 days), an OIDC federated credential scoped to the container; actions pinned by SHA; `workflow_dispatch` enabled; the same `just backup` can move to a Container Apps job later | Backups exist before the apps do; nothing else in Azure is needed for slice 01 |
| 4 | No deploy workflow exists; how is the checkbox "the deploy workflow runs `just backup` before `alembic upgrade`" handled? | A minimal `deploy.yml` now (recommended); move it to the deploy slice | **Moved to the deploy slice**, with: slice 01 delivers `just release-migrate` (backup, then `alembic upgrade head`, stopping on any failure) and local tests that a failing backup never invokes Alembic and a working one produces the dump first; pre-migration dumps under `pre-migration/`, named with the Alembic revision, kept about 60 days; slice 03's criterion: `deploy.yml` calls `just release-migrate` and never `alembic` directly | The guarantee is in one recipe, tested before any workflow uses it |
| 5 | A custom domain, or the default URL? | Default URL (recommended); custom domain; leave open | **The default `*.azurecontainerapps.io` URL** | No DNS or certificate work; closes the plan's open question |
| 6 | Does the nightly workflow also restore-test the dump it uploaded? | Every night (recommended); weekly; by hand only | **Every night**, on the blob downloaded back | The ping means "a restorable dump is stored", not "a dump ran" |
| 7 | Slice 05: nothing deletes a user; how are the acceptance accounts removed from production? | `journey delete-user` with a tested `app.user_delete` (recommended); a documented `DELETE` in psql; keep the accounts and delete only their data | **`journey delete-user`** | A migration and a CLI command in slice 05; the email is typed again before anything is deleted; every run uses new accounts and deletes them |

The user approved the plan this spec is written from.

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| The role is created by the bootstrap, not a migration | Roles belong to the cluster; migrations run as the owner, which cannot create roles |
| `JOURNEY_DATABASES` instead of a Neon copy of the bootstrap | One script for both places; Neon needs no test database |
| One exported snapshot for the dump and the manifest | Otherwise a write between them is a false failure |
| The manifest has an md5 per table, not only counts | A changed row keeps the count; the damaged-dump case needs the md5 |
| Restore as a temporary `journey_restore` (`BYPASSRLS`, member of `journey_owner`), not a superuser | Neon has no superuser, and the owner cannot load rows under `FORCE` RLS; the nightly test follows the recovery's own path (found by the review of this spec) |
| One `checks.sql` for the catalog test and the restore test | Two copies of the rules would drift apart (found by the review of this spec) |
| The IP limit fails closed in production | A missing header would otherwise switch it off silently (found by the review of this spec) |
| The throwaway server has no network | The restore never reaches anything but itself |
| `release-migrate` backs up even with nothing pending | Simpler and always safe; a dump costs seconds |
| Weekly and monthly copies are a second upload of the night's file | One dump a night, kept under three retentions; a second upload is simpler than an asynchronous server-side copy |
| The deploy workflow uses a second identity for the apps, not the backup one | The backup identity's credentials reach only the backup container; widening it would let a nightly run change production. Its role is on the two apps and the environment (updating an app needs the environment's join action), not the resource group (slice 03) |
| The database URL never holds the password | psql and pg_dump take the URL as an argument, visible in the process list; the password goes in `PGPASSWORD` |
| Rows are ordered by their own text in the manifest | No dependence on primary keys or collations; equal rows give equal text, so ties do not matter |
| `just restore` refuses a database that has schema `app` | A recovery can never write over data, production's included |
| `allowSharedKeyAccess: false` | No account key exists that could leak; only the federated identity writes |
| The federated credentials use GitHub's immutable subject (`repo:<owner>@<id>/<repo>@<id>:…`) | The repository presents it (`use_immutable_subject`), so the first nightly run failed against the name-only subject; with the IDs, a repository renamed or made again under the same name never gets the identity (slice 01b) |
| Public GHCR images | The images hold code, not secrets; no registry credential to rotate |
| The IP limit is 20 failures in 15 minutes and is not cleared by a success | Looser than the email's 5, so a shared address is rarely blocked; not cleared, so one valid account cannot reset a guessing run. Changing it needs your approval |
| `set_real_ip_from 0.0.0.0/0`, with `real_ip_recursive off` (slice 04, asked) | Without a VNet the environment's range is not known; any peer is the ingress, by the invariant above. Only the rightmost entry is ever taken. A CI test sends entries a client would choose before an address the ingress would append: rotating them does not escape the limit, and another last entry gets its own count |
| An IPv6 address counts as its /64 (slice 04, asked) | Rotating within a /64 costs a client nothing. A /64 slows rotation across a /56 or /48 but does not stop it: the limit per email stays the main control against guessing a password |
| An HMAC with a key the API holds, not a plain SHA-256 (slice 04, asked) | A dump or a database breach cannot be matched against every IPv4 address. A new key only restarts the counts, so it can be rotated freely |
| The key is always required, and a `dev-only-` key is refused in Container Apps (slice 04, asked) | No default can reach production; a key forgotten in `main.bicep` stops the deploy before any app changes |
| `minReplicas` stays 0 for the `api` (slice 04) | One replica always on would cost money every hour; the settings check before the update and the health check after it cover a revision that cannot start. **Superseded by spec 09**: a cold `api` took ~40 s, past the app's 15 s; it is now 1, at a smaller size |
| No address in any log, nginx's included (slice 04, asked) | It names the person; `peer` (the proxy) is logged so that a wrong `set_real_ip_from` can be seen |
| The acceptance script runs against production only by hand | A scheduled run would write test data into the real database |
| Only the API's startup probe calls `/api/health`; liveness and readiness check the port | The health route answers 503 while Neon is down. On liveness that restarts the app in a loop, and on readiness the ingress answers instead of the API, so the browser loses the API's own 503 (slice 02) |
| nginx sends the upstream's own Host (`$proxy_host`), not the browser's | Container Apps' internal ingress picks the app by Host; the browser's would route `/api/` back to `web`. The API reads no Host header (slice 02) |
| `api` accepts plain HTTP on its internal ingress | Only apps of the environment reach it; the browser's leg to `web` is HTTPS. Otherwise nginx would need TLS to the upstream for no gain (slice 02) |
| `api` gets 0.5 CPU and 1 GiB, `web` 0.25 CPU and 0.5 GiB | Argon2 needs memory and CPU at each login; nginx serves files (slice 02). **Since spec 09** the `api` is 0.25 CPU and 0.5 GiB, with a one-week check and a rule for going back |
| A backup is written to a hidden `.partial` name and renamed at the end | Bash can report status 0 to its exit trap when a signal stops it, so a cleanup that depends on the status could leave half an archive under its final name |
