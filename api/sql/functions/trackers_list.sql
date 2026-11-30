-- Inactive ones too.
-- Migration 0006 applies this file before 0008 adds craving_metric_id: PL/pgSQL resolves the
-- column at runtime, and DROP FUNCTION lets 0008 extend RETURNS TABLE on an existing database.
DROP FUNCTION IF EXISTS app.trackers_list();

CREATE FUNCTION app.trackers_list()
RETURNS TABLE (
  id uuid, name text, started_on date, active boolean, craving_metric_id uuid
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  SELECT t.id, t.name, t.started_on, t.active, t.craving_metric_id
  FROM app.abstinence_trackers t
  ORDER BY t.name;
END
$$;

GRANT EXECUTE ON FUNCTION app.trackers_list() TO journey_api;
