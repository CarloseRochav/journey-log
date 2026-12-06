-- Archives that topic only: its subtree is hidden through it. Keeps an earlier archived_at.
-- No row for an unknown topic.
CREATE OR REPLACE FUNCTION app.study_topic_archive(p_id uuid)
RETURNS TABLE (
  id uuid, parent_id uuid, title text, status text, "position" int,
  archived_at timestamptz, created_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  UPDATE app.study_topics t
  SET archived_at = coalesce(t.archived_at, now())
  WHERE t.id = p_id
  RETURNING t.id, t.parent_id, t.title, t.status, t.position, t.archived_at, t.created_at;
END
$$;

GRANT EXECUTE ON FUNCTION app.study_topic_archive(uuid) TO journey_api;
