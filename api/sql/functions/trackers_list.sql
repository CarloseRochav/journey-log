-- Inactive ones too
CREATE OR REPLACE FUNCTION app.trackers_list()
RETURNS TABLE (id uuid, name text, started_on date, active boolean)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT t.id, t.name, t.started_on, t.active
  FROM app.abstinence_trackers t
  ORDER BY t.name
$$;

GRANT EXECUTE ON FUNCTION app.trackers_list() TO journey_api;
