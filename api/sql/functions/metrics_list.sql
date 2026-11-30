-- By name; the key makes the order of equal names stable.
-- Migration 0004 applies this file before 0008 adds show_on_dashboard: PL/pgSQL resolves the
-- column at runtime, and DROP FUNCTION lets 0008 extend RETURNS TABLE on an existing database.
DROP FUNCTION IF EXISTS app.metrics_list(boolean);

CREATE FUNCTION app.metrics_list(p_include_archived boolean)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean, show_on_dashboard boolean
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  SELECT
    m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived,
    m.show_on_dashboard
  FROM app.metric_definitions m
  WHERE p_include_archived OR NOT m.archived
  ORDER BY m.name, m.key;
END
$$;

GRANT EXECUTE ON FUNCTION app.metrics_list(boolean) TO journey_api;
