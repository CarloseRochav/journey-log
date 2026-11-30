-- Payload: any of lapse_on, note. An absent key, or null, keeps its value. Voided ones too.
-- No row for an unknown lapse. JL409 lapse_before_start, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.lapse_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_lapse record;
  v_new date;
BEGIN
  SELECT l.tracker_id, l.lapse_on INTO v_lapse
  FROM app.abstinence_lapses l
  WHERE l.id = p_id
  FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  v_new := coalesce((p_payload->>'lapse_on')::date, v_lapse.lapse_on);

  -- Not for a date that stays: the start can have passed a voided lapse, and a new time zone
  -- can have put the date in the future
  IF v_new <> v_lapse.lapse_on THEN
    PERFORM app.lapse_check(v_lapse.tracker_id, v_new);
  END IF;

  RETURN QUERY
  UPDATE app.abstinence_lapses l
  SET lapse_on = v_new, note = coalesce(p_payload->>'note', l.note)
  WHERE l.id = p_id
  RETURNING l.id, l.tracker_id, l.lapse_on, l.note, l.created_at, l.voided_at, l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_update(uuid, jsonb) TO journey_api;
