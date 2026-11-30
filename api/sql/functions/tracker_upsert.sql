-- By name. Payload: name, and what app.tracker_create or app.tracker_update takes.
-- JL409 lapse_before_start, tracker_exists (created at the same time), JL422 date_in_future.
-- CLI only, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.tracker_upsert(p_payload jsonb)
RETURNS TABLE (id uuid, name text, started_on date, active boolean)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_id uuid;
BEGIN
  SELECT t.id INTO v_id FROM app.abstinence_trackers t WHERE t.name = p_payload->>'name';

  IF NOT FOUND THEN
    RETURN QUERY SELECT * FROM app.tracker_create(p_payload);
  ELSE
    RETURN QUERY SELECT * FROM app.tracker_update(v_id, p_payload);
  END IF;
END
$$;
