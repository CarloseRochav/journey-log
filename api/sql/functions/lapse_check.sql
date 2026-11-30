-- Whether the tracker exists and may have a lapse on this day. False for an unknown tracker.
-- JL409 lapse_before_start, JL422 date_in_future. Called by the lapse functions, as the owner:
-- no grant. Lock order: the lapse, then its tracker.
CREATE OR REPLACE FUNCTION app.lapse_check(p_tracker_id uuid, p_lapse_on date)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_started_on date;
BEGIN
  -- Locked against app.tracker_update until this transaction ends
  SELECT t.started_on INTO v_started_on
  FROM app.abstinence_trackers t
  WHERE t.id = p_tracker_id
  FOR SHARE;

  IF NOT FOUND THEN
    RETURN false;
  END IF;

  IF p_lapse_on < v_started_on THEN
    RAISE EXCEPTION 'lapse_before_start' USING ERRCODE = 'JL409';
  END IF;
  -- current_date: in the time zone of the user, which the API sets
  IF p_lapse_on > current_date THEN
    RAISE EXCEPTION 'date_in_future' USING ERRCODE = 'JL422';
  END IF;
  RETURN true;
END
$$;
