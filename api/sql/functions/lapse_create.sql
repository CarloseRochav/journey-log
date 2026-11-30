-- Payload: lapse_on, and optionally note. A date can have several.
-- No row for an unknown tracker. JL409 lapse_before_start, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.lapse_create(p_tracker_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_lapse_on date := (p_payload->>'lapse_on')::date;
BEGIN
  IF NOT app.lapse_check(p_tracker_id, v_lapse_on) THEN
    RETURN;
  END IF;

  RETURN QUERY
  INSERT INTO app.abstinence_lapses AS l (tracker_id, lapse_on, note)
  VALUES (p_tracker_id, v_lapse_on, coalesce(p_payload->>'note', ''))
  RETURNING l.id, l.tracker_id, l.lapse_on, l.note, l.created_at, l.voided_at, l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_create(uuid, jsonb) TO journey_api;
