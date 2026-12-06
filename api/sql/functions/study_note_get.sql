-- One note, trashed too, with the titles from the root to its topic. No row for an unknown
-- note.
CREATE OR REPLACE FUNCTION app.study_note_get(p_id uuid)
RETURNS TABLE (
  id uuid, topic_id uuid, topic_path text[], note_date date, title text, body text,
  source_label text, source_url text, minutes int,
  created_at timestamptz, updated_at timestamptz, deleted_at timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT
    n.id, n.topic_id, app.study_topic_path(n.topic_id), n.note_date, n.title, n.body,
    n.source_label, n.source_url, n.minutes, n.created_at, n.updated_at, n.deleted_at
  FROM app.study_notes n
  WHERE n.id = p_id
$$;

GRANT EXECUTE ON FUNCTION app.study_note_get(uuid) TO journey_api;
