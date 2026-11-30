-- Archives or restores. No row for an unknown metric.
CREATE OR REPLACE FUNCTION app.metric_archive(p_id uuid, p_archived boolean)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean
)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  UPDATE app.metric_definitions m
  SET archived = p_archived
  WHERE m.id = p_id
  RETURNING m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived;
$$;

GRANT EXECUTE ON FUNCTION app.metric_archive(uuid, boolean) TO journey_api;
