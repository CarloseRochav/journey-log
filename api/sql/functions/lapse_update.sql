-- Payload: any of lapse_on, lapse_time, note. An absent key keeps its value; null keeps lapse_on
-- and note, and clears lapse_time. Voided ones too.
-- No row for an unknown lapse. JL409 lapse_before_start, JL422 date_in_future, time_in_future.
-- Migration 0006 applies this file before 0012 adds lapse_time: as in lapse_create.sql.
DROP FUNCTION IF EXISTS app.lapse_update(uuid, jsonb);

CREATE FUNCTION app.lapse_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, lapse_time time, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_lapse record;
  v_new date;
  v_new_time time;
BEGIN
  SELECT l.tracker_id, l.lapse_on, l.lapse_time INTO v_lapse
  FROM app.abstinence_lapses l
  WHERE l.id = p_id
  FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  v_new := coalesce((p_payload->>'lapse_on')::date, v_lapse.lapse_on);
  v_new_time := CASE
    WHEN p_payload ? 'lapse_time' THEN (p_payload->>'lapse_time')::time(0)
    ELSE v_lapse.lapse_time
  END;

  -- Not for a moment that stays: the start can have passed a voided lapse, and a new time zone
  -- can have put the moment in the future
  IF v_new <> v_lapse.lapse_on OR v_new_time IS DISTINCT FROM v_lapse.lapse_time THEN
    PERFORM app.lapse_check(v_lapse.tracker_id, v_new, v_new_time);
  END IF;

  RETURN QUERY
  UPDATE app.abstinence_lapses l
  SET lapse_on = v_new, lapse_time = v_new_time, note = coalesce(p_payload->>'note', l.note)
  WHERE l.id = p_id
  RETURNING
    l.id, l.tracker_id, l.lapse_on, l.lapse_time, l.note, l.created_at, l.voided_at,
    l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_update(uuid, jsonb) TO journey_api;
