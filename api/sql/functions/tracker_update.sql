-- Payload: any of name, started_on, active. An absent key, or null, keeps its value.
-- No row for an unknown tracker. JL409 tracker_exists, lapse_before_start, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.tracker_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (id uuid, name text, started_on date, active boolean)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_current date;
  v_new date;
BEGIN
  -- Waits for lapses being written: app.lapse_check reads the tracker FOR SHARE
  SELECT t.started_on INTO v_current FROM app.abstinence_trackers t WHERE t.id = p_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  v_new := coalesce((p_payload->>'started_on')::date, v_current);

  -- Not for a start that stays: a new time zone can have put it in the future
  IF v_new <> v_current AND v_new > current_date THEN
    RAISE EXCEPTION 'date_in_future' USING ERRCODE = 'JL422';
  END IF;
  -- A new statement after the lock, so it sees those lapses
  IF EXISTS (
    SELECT FROM app.abstinence_lapses l
    WHERE l.tracker_id = p_id AND l.voided_at IS NULL AND l.lapse_on < v_new
  ) THEN
    RAISE EXCEPTION 'lapse_before_start' USING ERRCODE = 'JL409';
  END IF;

  RETURN QUERY
  UPDATE app.abstinence_trackers t
  SET
    name = coalesce(p_payload->>'name', t.name),
    started_on = v_new,
    active = coalesce((p_payload->>'active')::boolean, t.active)
  WHERE t.id = p_id
  RETURNING t.id, t.name, t.started_on, t.active;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'tracker_exists' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.tracker_update(uuid, jsonb) TO journey_api;
