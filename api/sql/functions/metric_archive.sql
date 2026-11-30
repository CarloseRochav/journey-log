-- Archives or restores. No row for an unknown metric.
-- Migration 0004 applies this file before 0008 adds show_on_dashboard: PL/pgSQL resolves the
-- column at runtime, and DROP FUNCTION lets 0008 extend RETURNS TABLE on an existing database.
DROP FUNCTION IF EXISTS app.metric_archive(uuid, boolean);

CREATE FUNCTION app.metric_archive(p_id uuid, p_archived boolean)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean, show_on_dashboard boolean
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  UPDATE app.metric_definitions m
  SET archived = p_archived
  WHERE m.id = p_id
  RETURNING
    m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived,
    m.show_on_dashboard;
END
$$;

GRANT EXECUTE ON FUNCTION app.metric_archive(uuid, boolean) TO journey_api;
