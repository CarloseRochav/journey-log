-- Hard-delete. False for an unknown KPI.
CREATE OR REPLACE FUNCTION app.kpi_delete(p_id uuid)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
BEGIN
  DELETE FROM app.kpis k WHERE k.id = p_id;
  RETURN FOUND;
END
$$;

GRANT EXECUTE ON FUNCTION app.kpi_delete(uuid) TO journey_api;
