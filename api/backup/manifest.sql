-- What a dump holds, one JSON object per line: the Alembic revision, then per table of schema
-- app its rows, its rows per user_id, and an md5 over its rows, then the note-body check of
-- spec 07. backup.sh runs it in the snapshot of the dump; restore-test.sh runs it on the
-- restored database, and the two outputs must be equal (spec 06). The caller opens the transaction, for SET LOCAL.
-- Runs in psql: each \gexec runs the statements that the query before it writes.

-- The text of a row must not depend on the server or the session
SET LOCAL TimeZone = 'UTC';
SET LOCAL DateStyle = 'ISO, YMD';
SET LOCAL IntervalStyle = 'postgres';
SET LOCAL extra_float_digits = 1;
SET LOCAL bytea_output = 'hex';

-- An empty database (before the first migration) has no alembic_version
SELECT CASE
  WHEN to_regclass('public.alembic_version') IS NULL
    THEN $q$SELECT jsonb_build_object('revision', NULL)::text$q$
  ELSE $q$SELECT jsonb_build_object(
      'revision', (SELECT string_agg(version_num, ',' ORDER BY version_num COLLATE "C")
                   FROM public.alembic_version))::text$q$
END \gexec

-- Generated columns are left out: a restore computes them again. Rows are ordered by their
-- own text in the C collation, which no server setting changes
SELECT format(
  $q$SELECT jsonb_build_object(
      'table', %L,
      'rows', count(*),
      'md5', md5(coalesce(string_agg(r, E'\n' ORDER BY r COLLATE "C"), '')),
      'per_user', %s)::text
    FROM (SELECT ROW(%s)::text AS r FROM app.%I) s$q$,
  c.relname,
  CASE WHEN u.has_user_id
    THEN format(
      $u$(SELECT coalesce(jsonb_object_agg(coalesce(g.u, 'null'), g.n), '{}'::jsonb)
          FROM (SELECT user_id::text AS u, count(*) AS n FROM app.%I GROUP BY user_id) g)$u$,
      c.relname)
    ELSE $u$'{}'::jsonb$u$
  END,
  cols.list,
  c.relname)
FROM pg_class c
CROSS JOIN LATERAL (
  SELECT string_agg(quote_ident(a.attname), ', ' ORDER BY a.attnum) AS list
  FROM pg_attribute a
  WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = ''
) cols
CROSS JOIN LATERAL (
  SELECT EXISTS (
    SELECT 1 FROM pg_attribute a
    WHERE a.attrelid = c.oid AND a.attname = 'user_id' AND NOT a.attisdropped
  ) AS has_user_id
) u
WHERE c.relnamespace = to_regnamespace('app') AND c.relkind IN ('r', 'p')
ORDER BY c.relname COLLATE "C" \gexec

-- Notes (spec 07): the number of notes and an md5 over every body, trashed notes and notes in
-- archived topics included (journey_backup bypasses RLS). A separate line, so a changed body
-- is named as such; restore-test.sh and restore.sh accept an archive made before it existed
SELECT $q$SELECT jsonb_build_object(
    'check', 'study_note_bodies',
    'notes', count(*),
    'md5', md5(coalesce(
      string_agg(id::text || ':' || md5(body), E'\n' ORDER BY id::text COLLATE "C"), '')))::text
  FROM app.study_notes$q$
WHERE to_regclass('app.study_notes') IS NOT NULL \gexec
