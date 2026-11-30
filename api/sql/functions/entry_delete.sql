-- With its tag links and values. False for an unknown entry.
CREATE OR REPLACE FUNCTION app.entry_delete(p_id uuid)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
BEGIN
  DELETE FROM app.entries e WHERE e.id = p_id;
  RETURN FOUND;
END
$$;

GRANT EXECUTE ON FUNCTION app.entry_delete(uuid) TO journey_api;
