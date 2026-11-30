-- Payload: name, started_on, and optionally active (true), craving_metric_id (null).
-- JL409 tracker_exists, JL422 date_in_future, unknown_metric.
-- Dropped first so 0008 can extend RETURNS TABLE on an existing 0007 database.
DROP FUNCTION IF EXISTS app.tracker_create(jsonb);

CREATE FUNCTION app.tracker_create(p_payload jsonb)
RETURNS TABLE (
  id uuid, name text, started_on date, active boolean, craving_metric_id uuid
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_craving_raw text;
  v_craving_id uuid;
BEGIN
  IF (p_payload->>'started_on')::date > current_date THEN
    RAISE EXCEPTION 'date_in_future' USING ERRCODE = 'JL422';
  END IF;

  IF p_payload ? 'craving_metric_id' AND p_payload->>'craving_metric_id' IS NOT NULL THEN
    v_craving_raw := p_payload->>'craving_metric_id';
    IF NOT pg_input_is_valid(v_craving_raw, 'uuid') THEN
      RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
    END IF;
    v_craving_id := v_craving_raw::uuid;
    IF NOT EXISTS (SELECT FROM app.metric_definitions m WHERE m.id = v_craving_id) THEN
      RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
    END IF;
  END IF;

  RETURN QUERY
  INSERT INTO app.abstinence_trackers AS t (name, started_on, active, craving_metric_id)
  VALUES (
    p_payload->>'name', (p_payload->>'started_on')::date,
    coalesce((p_payload->>'active')::boolean, true),
    v_craving_id
  )
  RETURNING t.id, t.name, t.started_on, t.active, t.craving_metric_id;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'tracker_exists' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.tracker_create(jsonb) TO journey_api;
