# Spec 07: Study notes

Phase 7 of [PLAN.md](../PLAN.md). Written 2026-12-02; every question and decision is in the [decision log](#decision-log).

## Goal

The app is the place to study: fields, topics and subtopics form a tree (for example Networking > Transport layer > TCP handshake), and dated notes in your own words go under any node. No other note tool is needed, so search, markdown, safe editing, export and backup are part of the phase, not extras.

**No real notes before backups.** Phase 7 starts after the backup and disaster-recovery slice of phase 6 is merged: the `journey_backup` role, the nightly dump, `just backup` and `just restore-test`. Slice 03 extends that work to the new tables.

## Out of scope

- `note_links` (labeled backlinks between notes) and a concept map view.
- Note revisions (keeping previous bodies): later, inside `study_note_save`, keeping the last 20 per note. Revisit after about a month of real use, or after the first costly overwrite.
- Attachments and images stored in the app. A note can link to a source URL.
- Sharing a note or a topic with anyone.
- Importing notes from another tool, or from an export.
- Spaced repetition, flash cards, reminders.
- A self-rated understanding per topic: a later feature, separate from `status`.
- A filter of the tree by status: later, if the badge is not enough.

## Design

### Tables

| Table | Columns | Migration |
| --- | --- | --- |
| `study_topics` | `id uuid`, `user_id uuid`, `parent_id uuid NULL`, `title text`, `status text`, `position int`, `archived_at timestamptz NULL`, `created_at timestamptz` | `0012` |
| `study_notes` | `id uuid`, `user_id uuid`, `topic_id uuid`, `note_date date`, `title text NULL`, `body text`, `source_label text NULL`, `source_url text NULL`, `minutes int NULL`, `created_at`, `updated_at`, `deleted_at timestamptz NULL`, `search tsvector` (generated) | `0013` |

The numbers are the next free ones today; a slice takes the next free number when it starts, since phase 6 may add migrations first.

Both are tenant tables: `ENABLE` and `FORCE ROW LEVEL SECURITY` and a `tenant_isolation` policy on `user_id = app.current_user_id()`, like every other one. `journey_api` has no grant on them.

**`study_topics`**

- `UNIQUE (user_id, id)`, and `FOREIGN KEY (user_id, parent_id) REFERENCES study_topics (user_id, id)`: a parent is always the same user's row. A null `parent_id` is a root, which `MATCH SIMPLE` allows.
- Titles are unique among siblings, ignoring case, at the root too: `CREATE UNIQUE INDEX … (user_id, parent_id, lower(title)) NULLS NOT DISTINCT`. Archived siblings count, so a restore never conflicts.
- `title`: trimmed, 1–200 characters. `status`: `text` with `CHECK (status IN ('active', 'paused', 'done'))`, default `active`; it never cascades to children, and paused and done topics stay visible and searchable (only archiving hides). The tree shows it as a badge. `position`: order among siblings, from 0.
- At most **6** levels, the root being level 1; notes are not levels. The limit is one SQL constant, `app.study_max_depth()` (an `IMMUTABLE` function returning 6, not granted, exempt in the coverage test), used by both create and move.
- Archiving hides a topic and its subtree, and keeps every note. Only an **empty** topic can be deleted (slice 08): no subtopic, archived ones included, and no note, trashed ones included, so a delete never loses a note. `app.study_topic_delete` is the only function that deletes a topic.

**`study_notes`**

- `FOREIGN KEY (user_id, topic_id) REFERENCES study_topics (user_id, id)`.
- Many notes per topic and day. `note_date` defaults to today in the user's time zone (`current_date`, as the API sets the session time zone) and can be changed.
- `title` up to 200 characters, `body` up to 200,000. `source_url` only `http://` or `https://`, up to 2,000 characters, so a rendered link can never be `javascript:`. `minutes` 0–1440.
- `updated_at` is the stale-copy check: an update sends the `updated_at` it read.
- `deleted_at` is the trash. A trashed note is in no list, search, log or Markdown export, and stays in the JSON export. It is purged at least 30 days after it was trashed, the next time the same user trashes a note.
- Index for listing: `(user_id, topic_id, note_date DESC, created_at DESC, id)` where `deleted_at IS NULL`.

### Search

- `search tsvector GENERATED ALWAYS AS (setweight(to_tsvector('simple', app.study_unaccent(coalesce(title, ''))), 'A') || setweight(to_tsvector('simple', app.study_unaccent(body)), 'B')) STORED`, with a GIN index. `'simple'` does not stem, so any language works the same; a word must match whole.
- `unaccent` is `STABLE`, and a generated column needs `IMMUTABLE`. `app.study_unaccent(text)` is an `IMMUTABLE` SQL wrapper that names the dictionary with its schema, `public.unaccent('public.unaccent'::regdictionary, $1)`, so it does not depend on `search_path`. A test checks that a word with and without accents matches both ways.
- The `unaccent` extension is created by the bootstrap script (`api/bootstrap/`), as the owner role cannot. Availability on Neon is checked before phase 6 ([PLAN.md](../PLAN.md#risks-and-open-questions)).
- A query is `websearch_to_tsquery('simple', app.study_unaccent(q))`: quotes, `or` and `-word` work as on a search engine.

### Functions

`SECURITY DEFINER SET search_path = app, pg_temp`, no user id, granted to `journey_api` unless marked otherwise. Write functions take one `jsonb` payload.

| Function | Slice | Does |
| --- | --- | --- |
| `study_topic_create(jsonb)` | 01 | `title`, `parent_id` (null for a root), `status`; placed last among its siblings |
| `study_topic_update(id, jsonb)` | 01 | Renames and changes `status` |
| `study_topic_move(id, parent_id, position)` | 01 | Moves under another parent (or to the root) at a position, and renumbers both sibling lists. Refuses its own subtree (`topic_cycle`) and a result deeper than the limit (`topic_too_deep`) |
| `study_topic_archive(id)` / `study_topic_restore(id)` | 01 | Sets or clears `archived_at` on that topic only. A topic under an archived one is hidden with it |
| `study_topic_delete(id)` | 08 | Deletes an empty topic and renumbers its siblings: `topic_not_empty` while it has a subtopic (archived too) or a note (trashed too). False for an unknown topic. Takes the tree's advisory lock |
| `study_topics_tree(include_archived)` | 01 | Every topic with `depth`, `path` (titles from the root), `archived` (itself or an ancestor) and `note_count` (its own live notes) and `total_note_count` (its subtree's), by a recursive CTE, ordered for display |
| `study_note_save(jsonb)` | 02 | **The only function that writes a note's content.** Without `id`, creates the note in a live topic, `note_date` defaulting to today. With `id`, updates it only if the payload's `updated_at` equals the stored one, else `stale_note`; it may change the topic. Revisions, when added, go inside this one function, without changing `study_notes` |
| `study_note_get(id)` | 02 | One note, trashed too, with its topic path |
| `study_notes_list(topic_id, include_subtopics, cursor, limit)` | 02 | Live notes, newest `note_date` first, cursor paginated like `entries_list`. Subtopics: the live subtree, archived branches left out |
| `study_note_trash(id)` / `study_note_restore(id)` | 02 | Sets or clears `deleted_at`. Trashing also purges this user's notes trashed more than 30 days ago |
| `study_notes_trash_list(cursor, limit)` | 02 | Trashed notes, most recently trashed first, with the days left |
| `study_unaccent(text)` | 02 | The `IMMUTABLE` wrapper above. **Not granted** to anyone; a written exemption in the coverage test |
| `study_search(q, topic_id, limit)` | 05 | Live notes matching `q`, optionally in a subtree: note id, topic id and path, `note_date`, title, snippet, rank. At most 50 |
| `study_log(from, to)` | 06 | Per day: notes and minutes |
| `study_week_totals(from, to)` | 06 | Per ISO week, empty weeks included: notes and minutes |
| `study_streak()` | 06 | Learning days (a day with a live note): current and longest, by gaps and islands as in `metric_streak` |
| `export_user_data()` | 02 | Adds `study_topics` and `study_notes` (`- 'user_id' - 'search'`), trashed notes included |

### Errors

Codes are strings, raised as `RAISE EXCEPTION '<code>' USING ERRCODE = 'JL4xx'`, like the existing API. The web client maps each to a message.

| Code | Status | When |
| --- | --- | --- |
| `not_found` | 404 | A topic or note that does not exist or is another user's |
| `unknown_topic` | 422 | A payload names a topic that does not exist or is another user's |
| `topic_archived` | 409 | A note created in, or moved to, an archived topic |
| `duplicate_topic_title` | 409 | A sibling already has the title, ignoring case |
| `topic_cycle` | 422 | A move under the topic itself or its descendant |
| `topic_too_deep` | 422 | A create or move past the depth limit |
| `stale_note` | 409 | The note changed since it was read |
| `topic_not_empty` | 409 | A delete of a topic that has a subtopic (archived too) or a note (trashed too) |

### Web

- `/study` and `/study/$topicId` (typed TanStack route params). A sidebar tree: expand and collapse, add a child, rename, move (a "Move to…" picker; drag and drop is not required), archive, and "Show archived".
- A topic page starts with its breadcrumb path (each ancestor a link) and lists its notes, with an **Include subtopics** toggle, on by default, kept in the URL (`?subtopics=false` when off).
- The note editor is the light `TextAreaField` of the entry form, so it follows the theme rule of phase 5.
- **Stale copy:** a 409 `stale_note` keeps your text in the editor and shows "Changed elsewhere": reload theirs (your text stays as the draft) or overwrite (a second update with the new `updated_at`).
- **Draft recovery:** while you type, the body is saved to `localStorage` under `study-draft:<note id>` or `study-draft:new:<topic id>`, in `try`/`catch` (storage can be blocked). A saved draft that differs from the server's body is offered on open; a successful save clears it.
- **Trash:** a page listing trashed notes with "Restore" and the days left.
- Markdown (slice 04): the shared markdown component of the entries page, plus math. Never `rehype-raw`.
- Search (slice 05): a box in the sidebar; results show the topic path and the snippet.
- Delete (slice 08): a **Delete** button on the page of a topic without subtopics or live notes, behind a confirmation; afterwards the parent's page (or `/study`) opens. A 409 `topic_not_empty` says what is left, such as notes in the trash.

### Markdown export (slice 07)

- `GET /api/export/notes` answers a zip (`journey-log-notes-<date>.zip`, `Content-Disposition: attachment`, `Cache-Control: no-store`), built in Python from `export_user_data()`: no second source.
- One folder per topic path, archived topics included; one file per live note: `YYYY-MM-DD-<title-slug>-<short id>.md`, the short id being the first 8 hex characters of the note's id. A note without a title uses `note`.
- **Slugs:** Unicode NFKD, accents dropped, lowercase, runs of anything but `a-z0-9` become one `-`, trimmed of `-`, at most 60 characters; empty becomes `untitled`. Sibling folders whose slugs collide (`C++` and `C#` are both `c`) get `-<short id>` of the topic, for all but the oldest. A slug can never be `.`, `..` or contain `/`; every entry is checked to stay inside the archive root before it is written.
- **Front matter** (YAML, every string quoted as a JSON string, which is valid YAML): `title`, `date`, `topic` (the path as a list), `minutes`, `source` (label and URL), `created`, `updated`. Then the body unchanged.
- `just export-notes <email> [dir]` writes the same tree to `exports/notes/` or a folder inside the gitignored `exports/`. It writes to a temporary folder and swaps it in, so a scheduled task never leaves half a tree.

### Backup policy for notes

| What | Number | Protects against |
| --- | --- | --- |
| Nightly encrypted plain-SQL `pg_dump` (phase 6) | Every night | Losing the database |
| `just backup` before every production migration (phase 6) | Every deploy with a migration | A migration that destroys data |
| Trash | 30 days | A note deleted by mistake between two dumps |
| JSON and Markdown exports, pulled by you | Monthly | Losing the provider, or the app: a portable copy readable without it |

Changing any of these numbers needs your approval.

- The dump covers the new tables once `journey_backup` can read them; `just restore-test` proves it (slice 03).
- A generated column is not dumped: Postgres computes `search` again on restore, and the restore test checks a search still finds a note.

### Rules that are easy to break

- **Two moves can make a cycle together.** Moving A under B and B under A at once: each check sees the old tree and passes. Every function that changes the tree's shape (create, move) first takes `pg_advisory_xact_lock` on the current user's id, so they run one after another.
- **Depth counts the subtree.** Moving a topic with 3 levels below it under a level-4 node gives 7 levels. The check is the new parent's depth + the moved subtree's height.
- **A recursive CTE over bad data never ends.** The tree query carries the path and stops on a repeated id, and also at depth 7: a cycle that slipped in shows up as a test failure, not a hung request.
- **`unaccent` must be wrapped, with its schema.** A wrapper that calls `unaccent(text)` without naming the dictionary depends on `search_path` and may give a different index than the query.
- **A snippet is text, not HTML.** `ts_headline` marks matches with `StartSel`/`StopSel`; they are control characters (`\u0002`, `\u0003`) that the web splits on, and the rest is rendered as text. Never `dangerouslySetInnerHTML`.
- **The snippet comes from the original text**, so the accents you wrote stay. A match written with another accent may then not be highlighted, although it is found. Accepted for v1.
- **Composite keys are the isolation of references.** An FK check ignores RLS; with `user_id` in the key, an id of another user's topic simply does not exist.
- **A delete must not race a create.** A child created under a topic while it is deleted: `study_topic_delete` takes the same advisory lock as create and move, and the foreign keys refuse what slips past as `topic_not_empty`, never a 500. A note saved into a topic deleted meanwhile is `unknown_topic`: `study_note_save` reads the topic again after locking it.
- **Every table is in the export in the PR that adds it**, or the export completeness test fails. `search` is left out: it is derived.
- **The purge sees only this user.** It runs inside a function as the current user, under RLS: it can never delete another user's trash.
- **`localStorage` can throw**, as in the theme: reading and writing drafts are guarded, and without storage there is simply no draft.
- **No personal data in the repo.** Tests, seeds and docs use neutral topics only, such as Networking > Transport layer > TCP handshake.

## Slices

One GitHub issue, one branch and one PR each, in order. Each depends on the one before; 01 depends on the backup and disaster-recovery slice of phase 6. Every slice: `just check` passes, and `tenant-reviewer`, `sql-reviewer` and `test-writer` are used (tests first).

### 01 · Topic tree

**Branch** `phase-7/01-topic-tree` · **Depends on** phase 6, backup and disaster recovery (`#83`) · **Issue** `#84`

- Migration: `study_topics`, RLS, indexes, the `study_topic_*` functions and `study_topics_tree`; `export_user_data` with `study_topics`.
- Routes under `/api/study/topics`; `just gen-client`; the sidebar tree and `/study/$topicId`.

**Verify**

- RLS enabled and forced, the cross-tenant test, and a case for each function in the coverage test.
- Creating a sibling with the same title in another case is refused, at the root too; the same title under another parent is allowed.
- A move under its own descendant is `topic_cycle`. Create and move both succeed at level 6 and are `topic_too_deep` at level 7; a move counts the moved subtree's height. Two concurrent crossed moves never leave a cycle.
- The topic page shows the breadcrumb path.
- Archiving hides the subtree and keeps its notes' counts; restoring shows it again.
- Another user's topic as a parent is `unknown_topic`; their ids answer 404.
- The export has the topics.
- By hand: build Networking > Transport layer > TCP handshake, move and archive a node, refresh a deep `/study/$topicId`.

### 02 · Notes in a topic

**Branch** `phase-7/02-notes` · **Depends on** 01 · **Issue** `#85`

- Migration: `study_notes`, RLS, `study_unaccent`, the generated `search` column and its GIN index, the note functions; `export_user_data` with `study_notes`. The bootstrap script creates `unaccent`.
- Routes; the topic page, the plain-text editor, the include-subtopics toggle, the stale-copy dialog, draft recovery, the trash page.

**Verify**

- RLS and cross-tenant tests; a note in another user's topic is `unknown_topic`.
- `study_note_save` is the only function that inserts into or updates the content of `study_notes` (a catalog test over the function bodies).
- An update with an old `updated_at` is 409 `stale_note` and changes nothing; with the current one it succeeds.
- Include subtopics lists the live subtree and leaves out archived branches; off, only the topic's own notes.
- A trashed note is in no list and in the JSON export; restore brings it back; a note trashed 31 days ago is purged when another note is trashed, one trashed 29 days ago is not, and another user's are never touched.
- `search` matches `resume` and `résumé` both ways.
- Web tests: the stale dialog keeps the typed text; a draft is offered after a reload, and blocked storage does not break the editor.

### 03 · Backup and restore coverage for notes

**Branch** `phase-7/03-backup-coverage` · **Depends on** 02 · **Issue** `#86`

- A test that `journey_backup` reads every row of both tables, every user's, and cannot write.
- `just restore-test` adds: row counts per user and table; an md5 over every note body, trashed and in archived topics included, equal before and after; a search that finds a known note after the restore; RLS still enabled and forced on both tables.
- `docs/RECOVERY.md`: the notes, and how to check them after a restore.

**Verify**

- `just restore-test` passes on a database with two users' topics and notes, trashed and archived ones included, and fails when a note body is changed after the dump.

### 04 · Markdown for notes

**Branch** `phase-7/04-markdown` · **Depends on** 03 · **Issue** `#87`

- The entries' `MarkdownBody` becomes a shared component; notes add `remark-math` and `rehype-katex` (with KaTeX's CSS) and code blocks. Never `rehype-raw`.

**Verify**

- Web tests: a table, a task list, inline and block math, a fenced code block; `<script>` and raw HTML render as text; a `javascript:` link is not a link.
- Both themes: math and code are readable.

### 05 · Full-text search

**Branch** `phase-7/05-search` · **Depends on** 04 · **Issue** `#88`

- `study_search`, its route, and the search box and results.

**Verify**

- Accents ignored both ways; `"exact phrase"`, `or` and `-word` work; trashed notes are never found; another user's notes are never found.
- Results carry the topic path; the snippet highlights through the markers and renders `<b>` in a note as text.
- An empty or punctuation-only query answers an empty list, not an error.

### 08 · Delete an empty topic

Added after slice 05 and done before 06 ([decision 9](#questions-asked)): the number is the next free one, the order is 05, 08, 06, 07.

**Branch** `phase-7/08-delete-topic` · **Depends on** 05 · **Issue** `#107`

- Migration: `study_topic_delete`; the route `DELETE /api/study/topics/{id}`; `just gen-client`; the button and its confirmation on the topic page.

**Verify**

- An empty topic is deleted and its siblings are renumbered from 0; a root topic too.
- A topic with a subtopic, an archived subtopic, a note or only a trashed note is `topic_not_empty` and changes nothing.
- Another user's topic, or an unknown id, answers 404 and changes nothing; the coverage test has the case.
- `study_topic_delete` is the only function that deletes from `study_topics` (the catalog test).
- A delete racing the creation of a child, or the save of a note, under it never leaves an orphan and never answers 500.
- Web: the button shows only without subtopics and live notes; cancelling the confirmation deletes nothing; a 409 shows its message.

### 06 · Study log and stats

**Branch** `phase-7/06-study-log` · **Depends on** 08 · **Issue** `#89`

- `study_log`, `study_week_totals`, `study_streak`; a study page with notes by date and weekly minutes; a dashboard card (this week's minutes and notes, current and longest streak).

**Verify**

- Empty weeks are present with zero; a trashed note counts nowhere; the streak follows the user's time zone; another user's notes count nowhere.

### 07 · Markdown export

**Branch** `phase-7/07-markdown-export` · **Depends on** 06 · **Issue** `#90`

- `GET /api/export/notes`, the button on `/settings/data`, and `just export-notes <email> [dir]`; `exports/` in `.gitignore`.

**Verify**

- Folders follow the topic paths; trashed notes are not in the zip and are in the JSON export.
- Slug tests: colliding siblings (`C++`, `C#`), accents, emoji only, `..`, `/`, very long titles; every entry stays inside the root.
- Front matter parses as YAML with a title containing `:` and `"`.
- `just export-notes` twice gives the same tree; an interrupted run leaves the previous one.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | The brief extends "the phase 5 backup issue", but phase 5 is complete and has none. Where does backup and disaster recovery go? | Phase 6, first slice (recommended); a new phase 5 issue; its own phase | **Phase 6, first slice** | Phase 7 depends on it; phase 5 stays as shipped |
| 2 | Maximum topic depth | 6 levels (recommended); 4; 8 | **6 levels**, with: the limit is one SQL constant used by create and move; move counts the subtree's height; tests at levels 6 and 7 for create and move; notes are not levels; the topic page shows a breadcrumb path | A deep enough tree that stays readable in the sidebar |
| 3 | Deleting a topic with notes or children | Archive only (recommended); archive, or delete when empty; delete trashes its notes | **Archive only** | No delete function for topics; a wrong click never loses a note, and a typo'd topic stays archived |
| 4 | "Include subtopics" default | On (recommended); off; remember the last choice | **On** | A field's page shows its whole subtree; `?subtopics=false` narrows it, and the URL keeps it |
| 5 | When the trash is purged | When a note is trashed (recommended); when the trash page opens; never automatically | **When a note is trashed**, per user, no scheduler | A note may stay longer than 30 days if nothing else is trashed, which errs on the safe side; reads never delete |
| 6 | Search configuration | `'simple'` + unaccent (recommended); `'english'` + unaccent; `'spanish'` + unaccent | **`'simple'` + unaccent** | Works the same for any language or a mix; no stemming, so `handshake` does not find `handshakes`. `websearch_to_tsquery` has no prefix syntax: prefix search is not in v1 |
| 7 | Note revisions in v1 or later | Later (recommended); in v1, the last N; in v1, all | **Later**, with: every write of a note's content goes through `app.study_note_save`, so revisions can be added inside that one function without changing `study_notes`; revisit after about a month of real use or the first costly overwrite; when added, keep the last 20 per note | No create/update pair: one save function. v1 relies on the stale-copy check, drafts, the trash and the nightly dump |
| 8 | The values of a topic's `status` (added: the brief names the column without values) | `active`/`paused`/`done` (recommended); `learning`/`review`/`mastered`; no status in v1 | **`active`, `paused`, `done`**, with: a `text` column with a `CHECK`, default `active`; no cascade to children; paused and done topics stay visible and searchable, only archiving hides; a badge in the tree, a filter later if needed; self-rated understanding stays out of status and is a later feature | Status says what you are doing with a topic, not how well you know it |
| 9 | Deleting a topic, asked after slice 05 (revises 3) | Delete only an empty one, a trashed note blocking (recommended); trashed notes deleted with the topic; trashed notes moved to the parent | **Delete only an empty topic**: no subtopic, archived ones included, and no note, trashed ones included; done next, before slice 06 | A typo'd or abandoned topic can go; a delete never loses a note, so the 30-day trash keeps its promise. A topic with trashed notes waits for their restore or purge |

### Decided without asking

| Decision | Reasoning |
| --- | --- |
| Rename is `study_topic_update(id, jsonb)`, with `status` | Write functions take one payload, as in the rest of the catalog |
| Archiving marks one topic; its subtree is hidden through it | Restoring cannot then bring back a child archived on its own |
| Archived siblings keep their titles reserved | A restore never fails on a duplicate |
| Shape changes of the tree take a per-user advisory lock | Concurrent moves can otherwise make a cycle |
| `source_url` only `http(s)` | A rendered `javascript:` link would run in the app |
| The search column is generated, not filled by a trigger | One expression, computed again on restore; the wrapper makes it possible |
| Snippet markers are control characters, not HTML | The snippet is rendered as text |
| The Markdown export is built from `export_user_data()` | One source for every format, as in phase 5 |
| Every file name carries the note's short id | Two notes of a day with the same title never collide |
| The study log, weekly totals and streak count notes under an archived topic; only trashed notes are left out | Archiving hides a topic, it does not undo the studying |
| `study_log` has a row only for a day with a note, newest first; `study_week_totals` has every week, oldest first | A log lists what happened; a chart needs every week |
| A live-note index on `(user_id, note_date)` (slice 06) | The listing index starts with the topic, and the stats read by date |
