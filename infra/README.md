# Infrastructure

Set up by hand, once, from your machine. Spec: [06-production.md](../docs/specs/06-production.md).
Recovery: [RECOVERY.md](../docs/RECOVERY.md).

Every password, URL and passphrase below is kept in your encrypted vault, a gpg file outside the
repo with a copy off the machine. Each value goes from the vault into GitHub by a pipe
(`<read one value> | gh secret set NAME`), never pasted by hand. None goes into the repo, a
chat or a shell history: the commands read them with `read -rs` or from the vault.

Run these commands in a terminal of your own: a hidden prompt needs one, and a shell without it
(such as an agent's) saves an empty secret.

## Backups (slice 01)

### 1. Secrets

Generate four with `openssl rand -hex 32` (letters and digits only: they go into URLs), and keep them:

- the backup passphrase (`JOURNEY_BACKUP_PASSPHRASE`): **without it, no dump can be read**;
- the passwords of `journey_owner`, `journey_api` and `journey_backup`.

### 2. Neon

1. Create the project `journey-log` on Postgres **17**, in the region closest to the Azure
   region you will use.
2. Note the owner role (usually `neondb_owner`), its password and the **direct** host (the one
   without `-pooler`).
3. Create the roles and the database `journey`, with the image of the backup tools:

   ```bash
   docker compose build backup
   read -rp "Neon direct host: " PGHOST; export PGHOST
   read -rp "Neon owner role: " PGUSER; export PGUSER
   for v in PGPASSWORD JOURNEY_OWNER_PASSWORD JOURNEY_API_PASSWORD JOURNEY_BACKUP_PASSWORD; do
     read -rsp "$v: " "$v"; echo; export "$v"
   done
   docker run --rm --env PGHOST --env PGUSER --env PGPASSWORD \
     --env PGDATABASE=neondb --env PGSSLMODE=require --env JOURNEY_DATABASES=journey \
     --env JOURNEY_OWNER_PASSWORD --env JOURNEY_API_PASSWORD --env JOURNEY_BACKUP_PASSWORD \
     journey-log-backup bash /opt/backup/00_roles.sh
   ```

4. Check, in Neon's SQL Editor:

   ```sql
   SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb
   FROM pg_roles WHERE rolname LIKE 'journey%';
   -- journey_backup: only rolbypassrls; journey_owner and journey_api: all false
   SELECT name FROM pg_available_extensions WHERE name = 'unaccent';  -- one row (phase 7)
   ```

   If Neon refuses `BYPASSRLS` for `journey_backup`, or `GRANT pg_read_all_data` fails with
   "Only roles with the ADMIN option…", stop: the design comes back for a decision. The owner role
   must have `BYPASSRLS` itself and `ADMIN` on `pg_read_all_data` to hand them on.

5. Check that a restore role is accepted too. Run step 3 again with
   `--env JOURNEY_RESTORE_PASSWORD` (any long value) added, then drop it in the SQL Editor:
   `DROP ROLE journey_restore;`

6. First migration, with a backup before it (of an empty database, which tests the path):

   ```bash
   export JOURNEY_BACKUP_DATABASE_URL="postgresql://journey_backup@$PGHOST/journey?sslmode=require"
   export JOURNEY_BACKUP_DB_PASSWORD=$JOURNEY_BACKUP_PASSWORD
   read -rsp "Backup passphrase: " JOURNEY_BACKUP_PASSPHRASE; echo; export JOURNEY_BACKUP_PASSPHRASE
   read -rsp "journey_owner password: " pw; echo
   export JOURNEY_MIGRATION_DATABASE_URL="postgresql://journey_owner:$pw@$PGHOST/journey?sslmode=require"
   just release-migrate
   just db-checks
   ```

### 3. Azure storage

```bash
az login
az group create --name rg-journey-backup --location <region>
az deployment group create --resource-group rg-journey-backup \
  --template-file infra/backup.bicep --parameters storageAccountName=<unique name>
```

The outputs are `clientId`, `tenantId` and `blobUrl`. The resource group gets a `CanNotDelete`
lock: removing a resource from it, or the group, needs the lock removed first, by hand.

The account has no keys: you read blobs with your own Entra identity, which needs a role on the
container. Give yourself read access, for recoveries:

```bash
az role assignment create --role "Storage Blob Data Reader" \
  --assignee "$(az ad signed-in-user show --query id -o tsv)" \
  --scope "$(az storage account show -n <unique name> --query id -o tsv)/blobServices/default/containers/backups"
```

### 4. Dead-man's switch

On healthchecks.io (free plan): a check `journey-backup nightly`, period **1 day**, grace
**2 hours**, notifications by email. Its ping URL is a secret.

### 5. GitHub environment `backup`

Settings → Environments → New environment `backup`; deployment branches: **Selected branches**,
`main`; no required reviewers (the nightly run would wait). Then:

```bash
gh variable set AZURE_CLIENT_ID --env backup         # output clientId
gh variable set AZURE_TENANT_ID --env backup         # output tenantId
gh variable set AZURE_SUBSCRIPTION_ID --env backup   # az account show --query id -o tsv
gh variable set JOURNEY_BACKUP_BLOB_URL --env backup # output blobUrl
```

The secrets, each piped from the vault (`vault-get NAME` stands for however your vault prints one
value, with no newline):

```bash
vault-get JOURNEY_BACKUP_PASSPHRASE | gh secret set JOURNEY_BACKUP_PASSPHRASE --env backup
vault-get JOURNEY_BACKUP_PASSWORD   | gh secret set JOURNEY_BACKUP_DB_PASSWORD --env backup
vault-get JOURNEY_BACKUP_PING_URL   | gh secret set JOURNEY_BACKUP_PING_URL --env backup
printf 'postgresql://journey_backup@%s/journey?sslmode=require' "$(vault-get NEON_HOST)" \
  | gh secret set JOURNEY_BACKUP_DATABASE_URL --env backup
```

- `JOURNEY_BACKUP_DB_PASSWORD` is the password the bootstrap gave `journey_backup` (step 2.3):
  the same vault value, or Neon answers `password authentication failed`.
- The database URL holds no password (`journey_backup@`, not `journey_backup:…@`) and the
  **direct** host; `checks.sh` and `backup.sh` refuse a URL with a password.
- The passphrase is the one `just release-migrate` used in step 2.6, so every dump opens with the
  copy in your vault.

A name missing from the vault prints nothing, and `gh secret set` saves that empty value without
an error. Check `vault-names` first; `gh secret list --env backup` then shows the 4 names, and
only the first run (section 6) proves their values.

The federated credential's subject is GitHub's immutable one, with the owner and repository IDs
(`backup.bicep`, `githubSubjectPrefix`). If `azure/login` fails with `AADSTS700213`, compare it
with `gh api repos/CarloseRochav/journey-log/actions/oidc/customization/sub --jq .sub_claim_prefix`.

### 6. First run

```bash
gh workflow run backup.yml && sleep 5 && gh run watch "$(gh run list -w backup.yml -L1 --json databaseId -q '.[0].databaseId')"
```

It is green, a blob is in `backups/nightly/`, and the check on healthchecks.io is up. Then
rehearse a recovery once: [RECOVERY.md](../docs/RECOVERY.md).

## The app (slice 02)

`infra/main.bicep`: a Container Apps environment (Consumption plan, Log Analytics kept 30 days),
`web` with a public HTTPS URL and `api` with none. Both scale to zero; the first request after a
quiet spell waits for `web`, `api` and Neon to wake.

Before it: Neon's roles and the first migration (slice 01, section 2), so the API has a schema to
answer from.

### 1. Images, pushed once by hand

From slice 03 the deploy workflow pushes them. The first time, from a clean checkout that has
this slice's `web/nginx.conf` (`Host $proxy_host`): its branch before the merge, `main` after.
An older web image sends `/api/` back to `web`.

```bash
gh auth refresh --scopes write:packages
gh auth token | docker login ghcr.io --username "$(gh api user --jq .login)" --password-stdin
sha=$(git rev-parse --short=12 HEAD)
src=org.opencontainers.image.source=https://github.com/CarloseRochav/journey-log
docker build --label "$src" -t "ghcr.io/carloserochav/journey-api:$sha" api
docker build --label "$src" --target prod -t "ghcr.io/carloserochav/journey-web:$sha" web
docker push "ghcr.io/carloserochav/journey-api:$sha"
docker push "ghcr.io/carloserochav/journey-web:$sha"
docker logout ghcr.io
```

Then, on GitHub, for each of `journey-api` and `journey-web`: your profile → Packages → the
package → Package settings → Change visibility → **Public**. The images hold code, never a
secret; public, Container Apps pulls them with no credential to store or rotate.

### 2. Deploy

The Neon URL is a parameter that `az` prompts for, without echo, when it is left out: it then
never reaches the shell history. It is Neon's **pooled** URL (the host with `-pooler`), as
`journey_api`, with its password:
`postgresql://journey_api:<password>@<pooled host>/journey?sslmode=require`.

```bash
az group create --name rg-journey --location <region>   # the region of the backups
az deployment group what-if --resource-group rg-journey \
  --template-file infra/main.bicep --parameters imageTag=$sha
# Expected: a Log Analytics workspace, the environment cae-journey, the apps api and web
az deployment group create --resource-group rg-journey \
  --template-file infra/main.bicep --parameters imageTag=$sha \
  --query properties.outputs.url.value -o tsv
```

The last line prints the public URL, `https://web.<…>.azurecontainerapps.io`.

### 3. Check

```bash
url=https://web.<…>.azurecontainerapps.io
curl -sS -o /dev/null -w '%{http_code}\n' "$url/"         # 200: the login page (the first call waits for the apps to wake)
curl -sS "$url/api/health"                                # {"status":"ok","db":"ok"}
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' "http://${url#https://}/"  # 301 to https
az containerapp show -g rg-journey -n api --query properties.configuration.ingress.external
# false: the api has no public URL
```

Open the URL on your phone: the login page loads, with the padlock. Logging in needs a user in
the production database, which this slice does not create.

### What it costs

Scaled to zero, nothing per second. Each app at work is billed per second of CPU and memory,
after Container Apps' monthly free grant, which one person's use should stay within; Log
Analytics charges per GB ingested. Check the first month's bill in Cost Management.

## Deploys (slice 03)

`.github/workflows/deploy.yml` runs after each green CI of a push to `main`, or by hand
(`gh workflow run deploy.yml`). It builds and pushes both images tagged with the commit's first
12 characters, runs `just release-migrate` (a dump into `pre-migration/`, then the migration),
updates `api` then `web`, and checks `/api/health` through the public URL. If the backup or the
migration fails, it stops before either app changes.

It signs in twice, as two identities that each reach one thing:

| Identity | Defined in | Reaches |
| --- | --- | --- |
| `id-journey-backup` | `backup.bicep` | The `backups` container: the pre-migration dump |
| `id-journey-deploy` | `deploy.bicep` | The apps `api` and `web`, and the environment `cae-journey` (updating an app needs its join action) |

### 1. Identities

```bash
# Adds the backup identity's `deploy` credential (githubEnvironments now defaults to both)
az deployment group what-if --resource-group rg-journey-backup \
  --template-file infra/backup.bicep --parameters storageAccountName=<unique name>
az deployment group create --resource-group rg-journey-backup \
  --template-file infra/backup.bicep --parameters storageAccountName=<unique name>

# The deploy identity, after main.bicep: the apps must exist
az deployment group create --resource-group rg-journey --template-file infra/deploy.bicep \
  --query properties.outputs.clientId.value -o tsv
```

### 2. GitHub environment `deploy`

Settings → Environments → New environment `deploy`; deployment branches: **Selected branches**,
`main`; no required reviewers: a merge to `main` is the decision to release.

```bash
gh variable set AZURE_CLIENT_ID --env deploy          # clientId of backup.bicep
gh variable set AZURE_DEPLOY_CLIENT_ID --env deploy   # clientId of deploy.bicep
gh variable set AZURE_TENANT_ID --env deploy
gh variable set AZURE_SUBSCRIPTION_ID --env deploy
gh variable set JOURNEY_BACKUP_BLOB_URL --env deploy
```

The secrets, from the vault, in a terminal of your own. The migration URL is `journey_owner`'s,
password included, on the **direct** host: Alembic, like `pg_dump`, cannot use the pooler.

```bash
vault-get JOURNEY_BACKUP_PASSPHRASE | gh secret set JOURNEY_BACKUP_PASSPHRASE --env deploy
vault-get JOURNEY_BACKUP_PASSWORD   | gh secret set JOURNEY_BACKUP_DB_PASSWORD --env deploy
printf 'postgresql://journey_backup@%s/journey?sslmode=require' "$(vault-get NEON_HOST)" \
  | gh secret set JOURNEY_BACKUP_DATABASE_URL --env deploy
printf 'postgresql://journey_owner:%s@%s/journey?sslmode=require' \
  "$(vault-get JOURNEY_OWNER_PASSWORD)" "$(vault-get NEON_HOST)" \
  | gh secret set JOURNEY_MIGRATION_DATABASE_URL --env deploy
```

`gh secret list --env deploy` shows the 4 names.

### 3. GHCR

The packages were pushed by hand (slice 02), so the workflow's token may not write to them yet.
For each of `journey-api` and `journey-web`: Package settings → Manage Actions access → Add
repository → `journey-log`, role **Write**.

### 4. First runs

A failure first, to see that nothing changes: set `JOURNEY_BACKUP_DB_PASSWORD` in `deploy` to a
wrong value (`openssl rand -hex 8 | gh secret set JOURNEY_BACKUP_DB_PASSWORD --env deploy`), then

```bash
az containerapp show -g rg-journey -n web --query 'properties.template.containers[0].image' -o tsv
gh workflow run deploy.yml && sleep 5 && gh run watch "$(gh run list -w deploy.yml -L1 --json databaseId -q '.[0].databaseId')"
az containerapp show -g rg-journey -n web --query 'properties.template.containers[0].image' -o tsv
```

The run fails at "Backup into pre-migration/, then migrate" and both images are unchanged. Set the
right value back (step 2) and run it again: green, a new blob in `backups/pre-migration/`, both
apps on the new tag. (A wrong passphrase would not do: any passphrase encrypts.)

## Study notes (phase 7, slice 02)

Migration 0014 needs the `unaccent` extension, which the bootstrap now creates in every database
and which the owner role cannot create. **Before merging** the PR that adds it (main deploys on
its own), run step 3 of [Neon](#2-neon) again: it is safe to rerun. Then, in the SQL Editor of
the `journey` database:

```sql
SELECT extname, extnamespace::regnamespace FROM pg_extension WHERE extname = 'unaccent';
-- one row: unaccent | public
```

Without it the deploy stops at the migration with "the unaccent extension is missing", after
the backup and before any change.

## Login limit per IP (phase 6, slice 04)

The API keys login failures per client address with an HMAC whose key only it holds
(`JOURNEY_LOGIN_IP_KEY`), and refuses to start without one. **Before merging** the PR that adds
it (main deploys on its own), make the key and deploy `main.bicep` once with it, keeping the
images that run now: an older image ignores the new settings, so this order is safe, and the
other one is not. From then on, `deploy.yml` refuses to update the apps if their settings lack
the key.

In a terminal of your own, with the vault open:

```bash
openssl rand -base64 48 | vault-add JOURNEY_LOGIN_IP_KEY   # once; again only to rotate it
```

Then deploy with `deploy_main`, which needs no prompt and no secret on a command line:
- it keeps the images that run now (the api's tag);
- it builds Neon's pooled URL for `journey_api` from the vault and stops unless it equals the
  one the api has, comparing hashes only;
- it writes both secrets to parameters files in RAM (`/dev/shm`), readable only by you and
  removed when `az` ends. `az` reads `@file` only from a regular file, not from `<(…)`.

```bash
deploy_main() (
  set -eo pipefail; umask 077
  vault-names >/dev/null || { echo "vault: run vault-open first" >&2; exit 1; }
  tag=$(az containerapp show -g rg-journey -n api \
    --query 'properties.template.containers[0].image' -o tsv | tr -d '\r'); tag=${tag##*:}
  [ ${#tag} -ge 7 ] || { echo "could not read the api's image tag" >&2; exit 1; }
  echo "tag: $tag"
  db_url() { printf 'postgresql://journey_api:%s@%s/journey?sslmode=require' \
    "$(vault-get JOURNEY_API_PASSWORD)" "$(vault-get NEON_HOST | sed 's/\./-pooler./')"; }
  current=$(az containerapp secret show -g rg-journey -n api --secret-name database-url \
    --query value -o tsv | tr -d '\r\n' | sha256sum)
  [ "$(db_url | sha256sum)" = "$current" ] \
    || { echo "the vault's URL is DIFFERENT from production's: stopping" >&2; exit 1; }
  echo "database URL: same as production"
  f=$(mktemp -p /dev/shm); g=$(mktemp -p /dev/shm); trap 'rm -f "$f" "$g"' EXIT
  vault-get JOURNEY_LOGIN_IP_KEY | python3 infra/key-parameter.py >"$f"
  db_url | python3 infra/key-parameter.py databaseUrl >"$g"
  az deployment group "$1" --resource-group rg-journey --template-file infra/main.bicep \
    --parameters imageTag="$tag" --parameters @"$f" --parameters @"$g"
)
deploy_main what-if
# Expected: api gains the secret login-ip-key, JOURNEY_LOGIN_IP_KEY and
# JOURNEY_REQUIRE_CLIENT_IP; web gains API_REAL_IP_FROM. Also listed, and only noise: the probes
# in another order, values Azure sets itself (traffic, exposedPort, workloadProfileName…) and
# reference(…) expressions shown unevaluated
deploy_main create
ls -A /dev/shm   # nothing left
```

A new key only starts the counts afresh: rotate it the same way whenever you like. Later deploys
of `main.bicep` (section 2) run through the same `deploy_main`.

After the merge's deploy, check that the address counted is your phone's (spec 06, slice 04),
with no address in any log. On the phone, over mobile data, look up its public address, then
fail one login for an email of no account. On your computer, from the repository:

```bash
phone=<the phone's address>
vault-get JOURNEY_LOGIN_IP_KEY | PYTHONPATH=api/src python3 -c '
import sys
from journey_api.auth.client_ip import client_ip_bucket, client_ip_hash
print(client_ip_hash(client_ip_bucket(sys.argv[1]), sys.stdin.read().strip().encode()).hex())
' "$phone"
```

In Neon's SQL Editor, as the owner, `SELECT encode(ip_hash, 'hex') FROM app.login_ip_attempts;`
lists that hash. (An IPv6 address counts as its /64, which the script applies too.)

## Production acceptance (phase 6, slice 05)

`.github/scripts/acceptance.sh` runs against production by hand, never on a schedule. It writes
to three users' journals, so it gets three accounts of its own. Those accounts and all their data
are deleted with `just delete-user` when it ends, whether it passes or not. `prod_acceptance`
does all of it:
- it makes a password for this run only, never stored, and three new emails, so an account
  left behind by an earlier run cannot get in the way;
- it builds `journey_owner`'s **direct** URL from the vault, for `create-user`, the script's
  `set-password` and `delete-user`. These run in Docker on your machine, against Neon. Compose
  also starts the local `db`, which they do not use;
- it runs the script, then deletes the three accounts, even when the script fails or is
  interrupted.

In a terminal of your own, from the repository, with the vault open and **without** `vault-load`:

```bash
prod_acceptance() (
  set -o pipefail; umask 077
  vault-names >/dev/null || { echo "vault: run vault-open first" >&2; exit 1; }
  url=https://web.<…>.azurecontainerapps.io
  JOURNEY_MIGRATION_DATABASE_URL=$(printf 'postgresql://journey_owner:%s@%s/journey?sslmode=require' \
    "$(vault-get JOURNEY_OWNER_PASSWORD)" "$(vault-get NEON_HOST)")
  ACCEPTANCE_PASSWORD=$(openssl rand -hex 24)
  run=$(date +%s)
  ACCEPTANCE_EMAIL=acceptance-$run@example.com
  ACCEPTANCE_OTHER_EMAIL=acceptance-other-$run@example.com
  ACCEPTANCE_LOCKED_EMAIL=acceptance-locked-$run@example.com
  export JOURNEY_MIGRATION_DATABASE_URL ACCEPTANCE_PASSWORD ACCEPTANCE_EMAIL \
    ACCEPTANCE_OTHER_EMAIL ACCEPTANCE_LOCKED_EMAIL
  emails=("$ACCEPTANCE_EMAIL" "$ACCEPTANCE_OTHER_EMAIL" "$ACCEPTANCE_LOCKED_EMAIL")
  # The email again on stdin is delete-user's confirmation. An account never created: "no user"
  trap 'for e in "${emails[@]}"; do just delete-user "$e" <<<"$e"; done' EXIT
  for e in "${emails[@]}"; do just create-user "$e" <<<"$ACCEPTANCE_PASSWORD" || exit 1; done
  bash .github/scripts/acceptance.sh "$url"
)
prod_acceptance
# Expected: the script's steps, then OK; then "Deleted … and all their data" three times
```

- Run it well away from the nightly dump (03:17 UTC), so no dump catches the test accounts. A
  deploy during the run would catch them in its `pre-migration/` dump.
- One run makes 9 logins from your address, 6 of them failures. The limit is 20 failures within
  15 minutes, so do not run it a third time within 15 minutes.
- If a delete fails (the network drops, for example), the "Deleted" lines show which. Run
  `just delete-user <email>` for that account, with the same `JOURNEY_MIGRATION_DATABASE_URL`.

## Warm api (spec 09, slice 01)

`main.bicep` keeps one `api` replica always running, at 0.25 vCPU / 0.5 GiB (about $5.83 a
month; the arithmetic is in spec 09). `deploy.yml` changes only images, so the new size and
scale take effect when you deploy `main.bicep`, after the PR is merged:

```bash
deploy_main what-if
# Expected for api: cpu 0.5 -> 0.25, memory 1Gi -> 0.5Gi, minReplicas 0 -> 1. Also the noise
# listed in the login-limit section
deploy_main create
```

Then, from the repository, with no vault needed:

```bash
az containerapp show -g rg-journey -n api \
  --query '{res: properties.template.containers[0].resources, scale: properties.template.scale.minReplicas}'
```

**Neon must still sleep.** Leave the app alone for 10 minutes, then look at the project's
compute in Neon's console: it should say *Idle* (suspended). If it stays *Active*, the pool's
open connection keeps it awake: spec 09 then sets `min_size=0`.

**After 7 days**, compare with the baseline in spec 09:

```bash
id=$(az containerapp show -g rg-journey -n api --query id -o tsv | tr -d '\r')
for m in WorkingSetBytes RestartCount; do
  az monitor metrics list --resource "$id" --metric "$m" --aggregation Maximum \
    --interval P1D --offset 7d --query "value[0].timeseries[0].data[].{t:timeStamp,max:maximum}" -o table
done
```

and the latency query in spec 09, in the Log Analytics workspace. If a rule is broken, set
`resources: { cpu: json('0.5'), memory: '1Gi' }` back in `main.bicep`, merge it, and run
`deploy_main create` again.
