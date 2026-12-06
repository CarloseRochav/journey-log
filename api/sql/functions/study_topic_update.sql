-- Payload: any of title, status; an absent or null key keeps its value. Never cascades to
-- children. No row for an unknown topic. JL409 duplicate_topic_title.
CREATE OR REPLACE FUNCTION app.study_topic_update(p_id uuid, p_payload jsonb)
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
  SET
    title = coalesce(btrim(p_payload->>'title', E' \t\n\r\f'), t.title),
    status = coalesce(p_payload->>'status', t.status)
  WHERE t.id = p_id
  RETURNING t.id, t.parent_id, t.title, t.status, t.position, t.archived_at, t.created_at;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'duplicate_topic_title' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.study_topic_update(uuid, jsonb) TO journey_api;
