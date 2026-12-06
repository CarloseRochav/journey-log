-- Restores that topic only: a child archived on its own stays archived.
-- No row for an unknown topic.
CREATE OR REPLACE FUNCTION app.study_topic_restore(p_id uuid)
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
  SET archived_at = NULL
  WHERE t.id = p_id
  RETURNING t.id, t.parent_id, t.title, t.status, t.position, t.archived_at, t.created_at;
END
$$;

GRANT EXECUTE ON FUNCTION app.study_topic_restore(uuid) TO journey_api;
