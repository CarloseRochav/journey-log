-- Payload: lapse_on, and optionally note and lapse_time (absent or null: unknown). A date can
-- have several. No row for an unknown tracker. JL409 lapse_before_start, JL422 date_in_future,
-- time_in_future.
-- Migration 0006 applies this file before 0012 adds lapse_time: PL/pgSQL resolves the column at
-- runtime, and DROP FUNCTION lets 0012 extend RETURNS TABLE on an existing database.
DROP FUNCTION IF EXISTS app.lapse_create(uuid, jsonb);

CREATE FUNCTION app.lapse_create(p_tracker_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, lapse_time time, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_lapse_on date := (p_payload->>'lapse_on')::date;
  v_lapse_time time := (p_payload->>'lapse_time')::time(0);
BEGIN
  IF NOT app.lapse_check(p_tracker_id, v_lapse_on, v_lapse_time) THEN
    RETURN;
  END IF;

  RETURN QUERY
  INSERT INTO app.abstinence_lapses AS l (tracker_id, lapse_on, lapse_time, note)
  VALUES (p_tracker_id, v_lapse_on, v_lapse_time, coalesce(p_payload->>'note', ''))
  RETURNING
    l.id, l.tracker_id, l.lapse_on, l.lapse_time, l.note, l.created_at, l.voided_at,
    l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_create(uuid, jsonb) TO journey_api;
