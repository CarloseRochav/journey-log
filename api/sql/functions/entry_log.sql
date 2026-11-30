-- Quick log. Payload: entry_date, metrics (as for app.entry_metrics_set). Creates the date's
-- entry if missing; never touches title, body or tags.
-- JL422 unknown_metric, metric_archived, invalid_value.
CREATE OR REPLACE FUNCTION app.entry_log(p_payload jsonb)
RETURNS TABLE (
  id uuid, entry_date date, title text, body text, tags text[], metrics jsonb,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_id uuid;
BEGIN
  -- One statement: another tab cannot create or delete the entry in between
  INSERT INTO app.entries AS e (entry_date)
  VALUES ((p_payload->>'entry_date')::date)
  ON CONFLICT (user_id, entry_date) DO UPDATE SET updated_at = now()
  RETURNING e.id INTO v_id;

  RETURN QUERY SELECT * FROM app.entry_metrics_set(v_id, p_payload->'metrics');
END
$$;

GRANT EXECUTE ON FUNCTION app.entry_log(jsonb) TO journey_api;
