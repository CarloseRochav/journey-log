-- Payload: name, started_on, and optionally active (true).
-- JL409 tracker_exists, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.tracker_create(p_payload jsonb)
RETURNS TABLE (id uuid, name text, started_on date, active boolean)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  IF (p_payload->>'started_on')::date > current_date THEN
    RAISE EXCEPTION 'date_in_future' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  INSERT INTO app.abstinence_trackers AS t (name, started_on, active)
  VALUES (
    p_payload->>'name', (p_payload->>'started_on')::date,
    coalesce((p_payload->>'active')::boolean, true)
  )
  RETURNING t.id, t.name, t.started_on, t.active;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'tracker_exists' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.tracker_create(jsonb) TO journey_api;
