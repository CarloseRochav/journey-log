-- By name; the key makes the order of equal names stable
CREATE OR REPLACE FUNCTION app.metrics_list(p_include_archived boolean)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived
  FROM app.metric_definitions m
  WHERE p_include_archived OR NOT m.archived
  ORDER BY m.name, m.key
$$;

GRANT EXECUTE ON FUNCTION app.metrics_list(boolean) TO journey_api;
