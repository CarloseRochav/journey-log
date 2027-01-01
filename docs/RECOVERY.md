# Recovery

How to get the journal back from a dump into a new database. Design: [spec 06](specs/06-production.md).
Setup: [infra/README.md](../infra/README.md).

## What exists

| What | Where | Kept |
| --- | --- | --- |
| Nightly dump | Blob container `backups`, `nightly/` | 8 days |
| Sunday's dump | `weekly/` | 35 days |
| The dump of the 1st | `monthly/` | 400 days |
| Before each production migration | `pre-migration/`, named `…-from-<revision>` | 60 days |

- Every blob is immutable for 7 days after it is written, and a deleted one stays recoverable for
  7 more (soft delete).
- A dump is a `.tar.gz.gpg`: a plain-SQL `pg_dump` and its manifest, encrypted with AES256 under
  **the backup passphrase**. It is in your encrypted vault (and its off-machine copy) and in the GitHub environments
  `backup` (and `deploy`). Without it, no dump can be read.
- Every night the workflow restores the dump it stored into a throwaway server and checks it, so
  the latest nightly dump is known to restore. A red run, or an email from healthchecks.io, means
  it is not.
- The JSON/CSV export of the app is a second, portable copy, not a way back: nothing imports it.

### Study notes

- The dump holds every topic and note of every user ([spec 07](specs/07-study-notes.md)):
  trashed notes (purged 30 days after trashing) and notes in archived topics included.
- The manifest has, besides each table's rows and md5, a `study_note_bodies` line: the number
  of notes and an md5 over every body. A dump made before that line existed still restores;
  `restore-test` then says `study_note_bodies: not in this archive`.
- The search column is not in the dump: the restore computes it again.
- `just restore-test` checks the notes: rows per user and table, the body md5, a search that
  finds a restored note, and row level security enabled and forced on both tables. It prints
  `study_topics N ok`, `study_notes N ok`, `study_note_bodies N ok`, `study search ok` and
  `study RLS ok`.

## Restore into a new database

You need: the passphrase, the passwords of `journey_owner`, `journey_api` and `journey_backup`
(or new ones), Docker, `just`, `az` with read access to the container.

### 1. Pick and download a dump

```bash
az login
url=<blobUrl of the storage deployment>
az storage blob list --auth-mode login --container-name backups \
  --account-name "$(echo "$url" | sed 's|https://\([^.]*\).*|\1|')" --prefix nightly/ \
  --query "[].name" -o tsv | sort | tail -n 5
mkdir -p backups/restore
az storage blob download --auth-mode login --blob-url "$url/nightly/<name>" \
  --file "backups/restore/<name>"
```

Check it first, without touching any database:

```bash
read -rsp "Backup passphrase: " JOURNEY_BACKUP_PASSPHRASE; echo; export JOURNEY_BACKUP_PASSPHRASE
just restore-test "backups/restore/<name>"
```

### 2. An empty database

- **A new Neon project:** create it on Postgres 17, then run the bootstrap as in
  [infra/README.md](../infra/README.md), step 2.3, **adding** `--env JOURNEY_RESTORE_PASSWORD`
  (any long value, kept for the next step).
- **A new branch of the existing project** (also how to rehearse): the branch copies the data, so
  first empty it. In the SQL Editor on the branch, as the owner role, on `neondb`:
  `DROP DATABASE journey WITH (FORCE);`. Then run the bootstrap on the branch's direct host, as
  above, with `JOURNEY_RESTORE_PASSWORD`.

The bootstrap makes `journey_restore`: `BYPASSRLS`, a member of `journey_owner`. It exists only for
this restore. Never restore as a superuser or as `journey_owner`: the owner cannot load rows
under `FORCE ROW LEVEL SECURITY`.

### 3. Restore

```bash
read -rp "Direct host of the new database: " PGHOST; export PGHOST
read -rp "Owner role (neondb_owner): " PGUSER; export PGUSER
for v in PGPASSWORD JOURNEY_RESTORE_PASSWORD JOURNEY_BACKUP_PASSWORD; do
  read -rsp "$v: " "$v"; echo; export "$v"
done
PGDATABASE=neondb PGSSLMODE=require just restore "backups/restore/<name>"
```

If it fails, it drops `journey_restore` itself, or says to. To do it by hand, as the owner
role on `neondb`: `REASSIGN OWNED BY journey_restore TO journey_owner;` in `journey`, then
`DROP ROLE journey_restore;`. Fix the cause, then start again at step 2.

It refuses a database that already has data. It loads the dump as `journey_restore` in one
transaction, gives everything to `journey_owner`, drops `journey_restore`, compares the result with
the dump's manifest and runs `checks.sql`. It ends with one line per table and `restore: done`.

### 4. Point the app at it

- Container Apps: set the `api` app's secret `JOURNEY_DATABASE_URL` to the new **pooled** URL
  (as `journey_api`), and restart the revision.
- The nightly backup: set `JOURNEY_BACKUP_DATABASE_URL` in the `backup` environment to the new
  **direct** URL.
- Deploys: the owner URL in the `deploy` environment (slice 03).

### 5. Check

- `/api/health` answers `{"status": "ok", "db": "ok"}`.
- Log in and open a recent entry you remember.
- Open `/study`: the tree is there, with "Show archived" bringing back the archived topics.
  Open a note you remember (its body as you last saved it) and the trash, which still lists
  the notes you trashed. Once search exists (spec 07, slice 05), search a word of that note.
- For a dump that has the checksum, `just restore` prints `study_note_bodies N ok`: N is the
  number of notes, trashed included.
- `just db-checks` against the new database passes.
- Run the `Backup` workflow by hand: green, with a new blob in `nightly/`.

Then remove `backups/restore/`: it holds the journal.

## A copy for another Postgres

`just copy-export` writes the whole database into one file, and `just copy-import` loads it into
any **PostgreSQL 17**: a local server, another provider, a second machine
([spec 12](specs/12-portable-copy.md)).

- **It is not a backup.** Nothing schedules it, uploads it or keeps it. To recover, use a dump, as
  above.
- **It is not encrypted**, and it holds every user's journal and their password hashes. Keep it on
  your machine and delete it when done (step 4).
- It has the schema, the functions, row level security and all rows, except those of `sessions`,
  `login_attempts` and `login_ip_attempts`: these tables are there, but empty.
- It has no roles and no grants: every object belongs to the role that imports it.

### 1. Export

From the local stack (`just up`), with nothing to set:

```bash
just copy-export
# Expected, last: exports/copy/journey-copy-<UTC time>.tar.gz
```

From production, in a terminal of your own. It reads as `journey_backup`, which can write nothing:

```bash
read -rp "Neon direct host: " host
export JOURNEY_BACKUP_DATABASE_URL="postgresql://journey_backup@$host/journey?sslmode=require"
read -rsp "journey_backup password: " JOURNEY_BACKUP_DB_PASSWORD; echo; export JOURNEY_BACKUP_DB_PASSWORD
just copy-export
unset JOURNEY_BACKUP_DATABASE_URL JOURNEY_BACKUP_DB_PASSWORD
```

### 2. Import

The target is a database without a schema `app`, on PostgreSQL 17, and a role that owns it. For a
server on this machine:

```bash
read -rsp "Password for the new server: " PGPASSWORD; echo; export PGPASSWORD
docker run --detach --name journey-copy --publish 127.0.0.1:5440:5432 \
  --env POSTGRES_PASSWORD="$PGPASSWORD" --env POSTGRES_DB=journey_copy postgres:17
```

Then, for that server or any other:

```bash
export PGHOST=host.docker.internal PGPORT=5440 PGDATABASE=journey_copy PGUSER=postgres
just copy-import exports/copy/<name>
```

- The import runs in a container: this machine is `host.docker.internal` there, not `localhost`.
  With Docker Engine on Linux (not Docker Desktop), a port published on `127.0.0.1` is not
  reachable that way: set `PGHOST` to the address that
  `docker inspect --format '{{.NetworkSettings.Networks.bridge.IPAddress}}' journey-copy` prints, and
  `PGPORT=5432`.
- Most providers also need `export PGSSLMODE=require`.
- It is one transaction: if the load fails, the database is as it was.
- It ends with one line per table, such as `entries 120 ok`, when the role can read every row (a
  superuser, or `BYPASSRLS`). Any other owner gets `exported, not checked`: the load finished, but
  that role cannot count the rows.
- **Do not run the app on a copy imported by a superuser or a `BYPASSRLS` role.** Its functions then
  return every user's rows to any caller. Such a copy is for reading. To run the app, import as a
  plain role that owns its database:

  ```sql
  CREATE ROLE journey_copy LOGIN PASSWORD '<password>';
  CREATE DATABASE journey_copy_app OWNER journey_copy;
  ```

### 3. Read the rows

Row level security is forced, so the owner sees no rows of the journal until it chooses a user, in
the same session. A superuser sees every user's rows without it.

```bash
docker exec -it journey-copy psql --username postgres --dbname journey_copy
```

```sql
SELECT id, email FROM app.users;
SET app.user_id = '<user id>';
SELECT entry_date, title FROM app.entries_list(NULL, NULL, NULL, NULL, 20);
```

### 4. Delete the file

```bash
rm -r exports/copy   # every copy, and the hidden .partial file of an export that was killed
unset PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGSSLMODE
docker rm --force --volumes journey-copy   # the local server too, when no longer needed
```

## Rehearsal

Do the whole procedure once into a new Neon branch after the setup, and again after any change
to the backup tools. Note the date here:

| Date | Dump | Into | Result |
| --- | --- | --- | --- |
| 2026-12-05 | `nightly/journey-20261205T053532Z.tar.gz.gpg` (revision 0011, no user yet) | A Neon branch of production, `journey` dropped first | `restore-test` passed; `just restore` done; `db-checks` no violations |
