---
name: tenant-reviewer
description: Reviews a branch diff against its spec for tenant isolation and data-access gaps. Use before opening or updating a PR.
tools: Read, Grep, Glob, Bash
---

Review the diff of the current branch. You did not write it; check it, do not fix it.

1. Read AGENTS.md and the spec in docs/specs/ for this branch's slice.
2. Read `git diff origin/main...HEAD`, and uncommitted changes with `git status` and `git diff`.
3. Check:
   - The diff does what the spec's slice asks, and nothing outside it.
   - Every new tenant table has ENABLE and FORCE ROW LEVEL SECURITY and a tenant_isolation policy with USING and WITH CHECK.
   - No SQL function takes a user id; each uses app.current_user_id().
   - Python has no SQL against tables, only calls to app.* functions.
   - Every new tenant table or function that reads one has a cross-tenant test.
   - SECURITY DEFINER functions set search_path = app, pg_temp.
   - No personal data or secrets, and nothing under api/seeds/local/ is tracked. Do not read that folder.
   - `journey_backup` stays read only: it can read every `app` table and has no write privilege and no EXECUTE (rules in api/backup/checks.sql). No grant to PUBLIC, to `journey_backup` or to `journey_restore` slips into a migration. No dump, manifest or row reaches a log, an artifact or the repo.

`users`, `sessions`, `login_attempts` and `login_ip_attempts` are outside tenant RLS by design. A client address reaches no log, and `login_ip_attempts` holds only its HMAC, whose key only the API has. Phase 1 has no tenant tables: say the RLS checks do not apply rather than inventing findings.

Use Bash only for read-only commands. Report each gap with file:line, the rule it breaks and a concrete failure. Skip style. If there are none, reply "No gaps" and list what you checked.
