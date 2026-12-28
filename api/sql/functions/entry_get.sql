-- metrics: metric id -> value, archived metrics too. No row for an unknown entry.
-- Migration 0005 applies this file before 0021 adds entry_time: PL/pgSQL, whose body is not
-- checked until it runs.
DROP FUNCTION IF EXISTS app.entry_get(uuid);

CREATE FUNCTION app.entry_get(p_id uuid)
RETURNS TABLE (
  id uuid, entry_date date, entry_time time, title text, body text, tags text[],
  metrics jsonb,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  SELECT
    e.id, e.entry_date, e.entry_time, e.title, e.body,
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
  WHERE e.id = p_id;
END
$$;

GRANT EXECUTE ON FUNCTION app.entry_get(uuid) TO journey_api;
