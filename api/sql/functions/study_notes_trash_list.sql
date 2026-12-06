-- Trashed notes, most recently trashed first, with the whole days left before the purge may
-- remove them (0 when it may already). The cursor is {deleted_at, id} of the last row of the
-- page before; null is the first page.
CREATE OR REPLACE FUNCTION app.study_notes_trash_list(p_cursor jsonb, p_limit integer)
RETURNS TABLE (
  id uuid, topic_id uuid, topic_path text[], note_date date, title text,
  deleted_at timestamptz, days_left int
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT
    n.id, n.topic_id, app.study_topic_path(n.topic_id), n.note_date, n.title, n.deleted_at,
    greatest(
      -- Hours, as the purge in app.study_note_trash counts
      0, ceil(extract(epoch FROM n.deleted_at + interval '720 hours' - now()) / 86400)
    )::int
  FROM app.study_notes n
  WHERE n.deleted_at IS NOT NULL
    AND (
      p_cursor IS NULL
      OR (n.deleted_at, n.id) < ((p_cursor->>'deleted_at')::timestamptz, (p_cursor->>'id')::uuid)
    )
  ORDER BY n.deleted_at DESC, n.id DESC
  LIMIT p_limit
$$;

GRANT EXECUTE ON FUNCTION app.study_notes_trash_list(jsonb, integer) TO journey_api;
