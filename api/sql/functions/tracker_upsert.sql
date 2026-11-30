-- By name. Payload: name, what app.tracker_create or app.tracker_update takes, and optionally
-- craving_metric_key (resolved to craving_metric_id for the current user).
-- JL409 lapse_before_start, tracker_exists (created at the same time),
-- JL422 date_in_future, unknown_metric.
-- CLI only, as the owner: no grant.
DROP FUNCTION IF EXISTS app.tracker_upsert(jsonb);

CREATE FUNCTION app.tracker_upsert(p_payload jsonb)
RETURNS TABLE (
  id uuid, name text, started_on date, active boolean, craving_metric_id uuid
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_id uuid;
  v_metric_id uuid;
  v_payload jsonb := p_payload;
BEGIN
  IF p_payload ? 'craving_metric_key' THEN
    IF p_payload->>'craving_metric_key' IS NULL THEN
      v_payload := (v_payload - 'craving_metric_key')
        || jsonb_build_object('craving_metric_id', NULL);
    ELSE
      SELECT m.id INTO v_metric_id
      FROM app.metric_definitions m
      WHERE m.key = p_payload->>'craving_metric_key';
      IF NOT FOUND THEN
        RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
      END IF;
      v_payload := (v_payload - 'craving_metric_key')
        || jsonb_build_object('craving_metric_id', v_metric_id);
    END IF;
  END IF;

  SELECT t.id INTO v_id FROM app.abstinence_trackers t WHERE t.name = v_payload->>'name';

  IF NOT FOUND THEN
    RETURN QUERY SELECT * FROM app.tracker_create(v_payload);
  ELSE
    RETURN QUERY SELECT * FROM app.tracker_update(v_id, v_payload);
  END IF;
END
$$;
