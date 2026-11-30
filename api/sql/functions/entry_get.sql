-- metrics: metric id -> value, archived metrics too. No row for an unknown entry.
CREATE OR REPLACE FUNCTION app.entry_get(p_id uuid)
RETURNS TABLE (
  id uuid, entry_date date, title text, body text, tags text[], metrics jsonb,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT
    e.id, e.entry_date, e.title, e.body,
    ARRAY(
      SELECT t.name
      FROM app.entry_tags et
      JOIN app.tags t ON t.user_id = et.user_id AND t.id = et.tag_id
      WHERE et.user_id = e.user_id AND et.entry_id = e.id
      ORDER BY t.name
    ),
    (
      SELECT coalesce(jsonb_object_agg(em.metric_id, em.value), '{}')
      FROM app.entry_metrics em
      WHERE em.user_id = e.user_id AND em.entry_id = e.id
    ),
    e.created_at, e.updated_at
  FROM app.entries e
  WHERE e.id = p_id
$$;

GRANT EXECUTE ON FUNCTION app.entry_get(uuid) TO journey_api;
