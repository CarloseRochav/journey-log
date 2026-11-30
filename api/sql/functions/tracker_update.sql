-- Payload: any of name, started_on, active, craving_metric_id. An absent key keeps its value;
-- null keeps name, started_on and active, and clears craving_metric_id.
-- No row for an unknown tracker.
-- JL409 tracker_exists, lapse_before_start, JL422 date_in_future, unknown_metric.
-- Dropped first so 0008 can extend RETURNS TABLE on an existing 0007 database.
DROP FUNCTION IF EXISTS app.tracker_update(uuid, jsonb);

CREATE FUNCTION app.tracker_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, name text, started_on date, active boolean, craving_metric_id uuid
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_current date;
  v_new date;
  v_craving_raw text;
  v_craving_id uuid;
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
  UPDATE app.abstinence_trackers t
  SET
    name = coalesce(p_payload->>'name', t.name),
    started_on = v_new,
    active = coalesce((p_payload->>'active')::boolean, t.active),
    craving_metric_id = CASE
      WHEN p_payload ? 'craving_metric_id' THEN v_craving_id
      ELSE t.craving_metric_id
    END
  WHERE t.id = p_id
  RETURNING t.id, t.name, t.started_on, t.active, t.craving_metric_id;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'tracker_exists' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.tracker_update(uuid, jsonb) TO journey_api;
