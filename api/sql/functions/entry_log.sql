-- Quick log. Payload: entry_date, metrics (as for app.entry_metrics_set). Writes to
-- the date's own quick log entry (is_day_log), never to one written by hand. Creates it if
-- missing, with the time if the date is today; never touches title, body, tags or a stored
-- time. An entry of another date than today cannot change (spec 13).
-- JL409 entry_locked; JL422 unknown_metric, metric_archived, invalid_value.
DROP FUNCTION IF EXISTS app.entry_log(jsonb);

CREATE FUNCTION app.entry_log(p_payload jsonb)
RETURNS TABLE (
  id uuid, entry_date date, entry_time time, title text, body text, tags text[],
  metrics jsonb,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_id uuid;
  v_date date := (p_payload->>'entry_date')::date;
BEGIN
  -- One statement: another tab cannot create or delete the entry in between
  INSERT INTO app.entries AS e (entry_date, is_day_log, entry_time)
  VALUES (
    v_date,
    true,
    -- Cut to the minute: a cast to time(0) would round, at the end of a day to 24:00
    CASE WHEN v_date = current_date THEN date_trunc('minute', localtimestamp)::time END
  )
  ON CONFLICT (user_id, entry_date) WHERE is_day_log DO UPDATE SET updated_at = now()
    WHERE e.entry_date = current_date
  RETURNING e.id INTO v_id;
  IF v_id IS NULL THEN
    RAISE EXCEPTION 'entry_locked' USING ERRCODE = 'JL409';
  END IF;

  RETURN QUERY SELECT * FROM app.entry_metrics_set(v_id, p_payload->'metrics');
END
$$;

GRANT EXECUTE ON FUNCTION app.entry_log(jsonb) TO journey_api;
