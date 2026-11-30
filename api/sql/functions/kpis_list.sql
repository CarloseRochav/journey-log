-- Ordered by metric name, key (for ties), period, then id
CREATE OR REPLACE FUNCTION app.kpis_list()
RETURNS TABLE (
  id uuid, metric_id uuid, name text, period text, agg text, target numeric, direction text
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT k.id, k.metric_id, k.name, k.period, k.agg, k.target, k.direction
  FROM app.kpis k
  JOIN app.metric_definitions m ON m.user_id = k.user_id AND m.id = k.metric_id
  ORDER BY m.name, m.key, k.period, k.id
$$;

GRANT EXECUTE ON FUNCTION app.kpis_list() TO journey_api;
