-- The lapse counts again. One that was not voided stays as it is.
-- No row for an unknown lapse. JL409 lapse_before_start, JL422 date_in_future, time_in_future.
-- Migration 0006 applies this file before 0012 adds lapse_time: as in lapse_create.sql.
DROP FUNCTION IF EXISTS app.lapse_unvoid(uuid);

CREATE FUNCTION app.lapse_unvoid(p_id uuid)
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
BEGIN
  SELECT l.tracker_id, l.lapse_on, l.lapse_time, l.voided_at INTO v_lapse
  FROM app.abstinence_lapses l
  WHERE l.id = p_id
  FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  -- The start can have passed a voided lapse
  IF v_lapse.voided_at IS NOT NULL THEN
    PERFORM app.lapse_check(v_lapse.tracker_id, v_lapse.lapse_on, v_lapse.lapse_time);
  END IF;

  RETURN QUERY
  UPDATE app.abstinence_lapses l
  SET voided_at = NULL, void_reason = NULL
  WHERE l.id = p_id
  RETURNING
    l.id, l.tracker_id, l.lapse_on, l.lapse_time, l.note, l.created_at, l.voided_at,
    l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_unvoid(uuid) TO journey_api;
