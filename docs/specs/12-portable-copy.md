# Spec 12: A copy for any Postgres

Written 2026-12-13. Not a phase of [PLAN.md](../PLAN.md): one tool beside the backups of
[spec 06](06-production.md). Every question and decision is in the
[decision log](#decision-log).

## Goal

`just backup` makes an encrypted archive that only `just restore` can read. That restore needs
the app's roles, the bootstrap and gpg ([RECOVERY.md](../RECOVERY.md)). This spec adds a plain
copy of the database that loads into **any PostgreSQL 17**: a local server, another provider, a
second machine. The copy has the same schema, functions, row-level security and rows as the
source, so it could also run journey-log. Its objects belong to whoever imports it.

## Out of scope

- **A backup.** The copy is not encrypted, not uploaded and not scheduled. `just backup` stays
  the backup and the way to recover.
- **One user's data**, or merging into a database that already has data.
- **Another major version** than 17, or the app's roles and grants in the target.
- **Keeping the copy in sync.** Each export is a snapshot of one moment.

## Design

Both scripts live in the backup image (`api/backup/Dockerfile`, `postgres:17` client tools),
beside `backup.sh`, and follow its rules: `set -euo pipefail`, every secret from the
environment, never as an argument and never printed, no `set -x`, and no partial file left
behind on failure.

### `just copy-export`

- **Source and role:** those of `backup.sh`: `JOURNEY_BACKUP_DATABASE_URL` without its password,
  and `PGPASSWORD`, as `journey_backup`. That role is `BYPASSRLS`, so the copy holds every user's
  rows.
- **One snapshot:** as in `backup.sh`, the manifest and `pg_dump --snapshot` read one exported
  snapshot.
- **Dump:**
  - `pg_dump --format=plain --no-owner --no-privileges --quote-all-identifiers`;
  - `--exclude-extension='*'`, because the import creates `unaccent` itself;
  - `--exclude-table-data` for `app.sessions`, `app.login_attempts` and
    `app.login_ip_attempts`. Their tables are in the copy, but empty.
- **Manifest:** `manifest.sql`, the same query as the backups, with the three tables above
  counted as empty.
- **File:** `exports/copy/journey-copy-<UTC yyyymmddThhmmssZ>.tar.gz`, holding `dump.sql` and
  `manifest.jsonl`, mode 600. `exports/` is already gitignored.
- **Header:** the first lines of `dump.sql` are comments with the Alembic revision and the time
  of the export.

### `just copy-import <file>`

- **Target:** the database at `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` and
  `PGSSLMODE`, as for `just restore`. The importing role must own that database.
- **Refusals**, each before anything is written:
  - the server is not PostgreSQL 17 (`server_version_num`);
  - schema `app` already exists;
  - the archive has no `dump.sql` or no `manifest.jsonl`.
- **Load:**
  1. `CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public`. It is a trusted extension, so a
     database owner can create it without being a superuser.
  2. `psql --single-transaction --set ON_ERROR_STOP=1` with `dump.sql`. Every object then
     belongs to the importing role.
- **Check:** `manifest.sql` on the target, compared with `manifest.jsonl`; any difference fails,
  with the table named and never its rows.
  - Reading every row needs a role that RLS does not stop: a superuser, or a role with
    `BYPASSRLS`.
  - Otherwise the script says that it cannot check, and why, and exits with success: the load
    itself was one transaction and finished.
- **Output:** one line per table (name, rows), then how to read the rows. Either
  `SET app.user_id = '<user id>'` in the session, or a superuser. The tables keep
  `FORCE ROW LEVEL SECURITY`, so their owner sees nothing without one of the two.

### To verify in slice 01, not to assume

- **The order of the dump.** A non-superuser owner can load the rows only if `pg_dump` writes
  `ENABLE` / `FORCE ROW LEVEL SECURITY` and the policies after the data. If it does not, the
  import loads in two passes: `pg_restore`-style sections (`--section=pre-data`, `data`,
  `post-data`) from a custom-format dump. The test below decides it.
- **The functions' `search_path`.** Every `SECURITY DEFINER` function sets
  `search_path = app, pg_temp`, so it works under any owner. The test calls one function as the
  importing owner to prove it.

## Rules that are easy to break

- **The file is not encrypted.** It stays under `exports/`, nothing uploads it, and the docs say
  to delete it when done.
- **No sessions and no login attempts in the copy.** A copied session token would sign someone
  in on the copy. The users keep their Argon2 hashes.
- **Never into a database that has data.** The import refuses when schema `app` exists.
- **Secrets only from the environment**, as in every backup script.
- **A superuser's copy has no tenant isolation.** The functions are `SECURITY DEFINER`, so they run
  as the importing role. If that role is a superuser or has `BYPASSRLS`, they return every user's
  rows to any caller. Such a copy is for reading, not for running the app; the import says so.
- **The copy keeps RLS forced.** Dropping it would change the schema, and the copy would no
  longer be the app's.

## Slices

One issue, one branch and one PR each, in this order. Every slice: `just check` passes, and
`tenant-reviewer` reports no gaps.

### 01 · Export and import

**Branch** `spec-12/01-copy` · **Depends on** this spec

- `api/backup/copy-export.sh`, `api/backup/copy-import.sh`, the recipes `copy-export` and
  `copy-import`, and a test `.github/scripts/copy-test.sh`, run in CI as `backup-test.sh` is.

**Verify**

- `copy-test.sh`, against the dev stack with two users' data, imports into a throwaway
  `postgres:17` twice: as `postgres`, and as a plain role that owns the database. Each time:
  - the manifests agree (as `postgres`), or the check is skipped with its message (as the plain
    owner);
  - `sessions`, `login_attempts` and `login_ip_attempts` are empty;
  - every tenant table still has RLS enabled and forced, and its `tenant_isolation` policy;
  - with `app.user_id` set, the plain owner sees only that user's rows, and `app.entries_list`
    works. As `postgres`, every row shows, and the import warns about it;
  - a second import into the same database is refused, and changes nothing;
  - a server that is not 17 is refused.
- No secret appears in the output of either script.

### 02 · Docs

**Branch** `spec-12/02-copy-docs` · **Depends on** 01

- `docs/RECOVERY.md` gains "A copy for another Postgres": what the copy is and is not, the two
  commands, reading the rows, deleting the file afterwards.
- AGENTS.md's command list gains `just copy-export` and `just copy-import <file>`.

**Verify**

- Following the new section from start to end, on a local `postgres:17`, gives a database where
  `SET app.user_id` shows that user's entries.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | What should a new import script do that `just backup` and `just restore` do not? | A copy for any Postgres; one user's data into another journey-log database; one command around the current restore | **A copy for any Postgres** | This spec |
| 2 | The tables keep RLS, so a normal role sees no rows without `app.user_id`. What should the copy do? | Keep it identical (recommended); plain tables to query | **Identical** | RLS stays forced; the import prints how to read the rows |
| 3 | The copy is not encrypted. What does it leave out? | Sessions and login limits (recommended); password hashes too; encrypt it instead | **Sessions and login limits** | Their tables are copied empty; users keep their hashes, so a copy that runs the app keeps its logins |

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| The target from `PG*` variables, not a URL argument | As `just restore`: no secret on a command line |
| Read as `journey_backup` | The role and source `backup.sh` already use; it sees every user's rows and can write none |
| A tar of `dump.sql` and `manifest.jsonl` | The import can check the rows, as `restore-test` does |
| The check skipped, not failed, without a role that bypasses RLS | Most hosted servers give no superuser; the load was one transaction either way |
| PostgreSQL 17 only | The dump's syntax and the backup image's tools are 17's |
| The plain dump is loaded as it is, without sections (slice 01) | `copy-test.sh` proves it: `pg_dump` enables RLS and writes the policies after the data, so an owner without `BYPASSRLS` loads the rows. The functions work under that owner too |
| `unaccent` is created in the transaction of the dump (slice 01) | A load that fails then leaves nothing at all, the extension included |
| The manifest lines of the three empty tables are rewritten in the export (slice 01) | `manifest.sql`, which the backups depend on, stays as it is. The import compares them with the real empty tables, so a wrong line fails the test |
| Without the check, the counts printed are those of the export, marked "not checked" (slice 01) | The owner cannot count rows under forced RLS |
| A difference from the manifest fails after the load, and the copy stays (slice 01) | The manifest can only be read once the rows are in. The message says so |
| `copy-import` reaches this machine as `host.docker.internal` (slice 01) | It runs in a container, whose `localhost` is the container itself |
| An import as a superuser warns, and is not refused (slice 01) | Found by the review: its functions ignore `app.user_id`. Reading the copy is its main use, and only such a role can check the rows |
| A failed load shows a line and an SQLSTATE, not the message (slice 01) | Found by the review: a message can quote a row, and its words and quotes depend on the server's language |
| The export writes to a partial name and renames it at the end (slice 01) | Found by the review: bash can report status 0 to its exit trap when a signal stops it |
