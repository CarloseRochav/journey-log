-- Payload: metric_id, period, agg, target, direction, and optionally name ('').
-- JL422 unknown_metric, metric_archived, invalid_kpi.
CREATE OR REPLACE FUNCTION app.kpi_create(p_payload jsonb)
RETURNS TABLE (
  id uuid, metric_id uuid, name text, period text, agg text, target numeric, direction text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_metric_raw text;
  v_metric_id uuid;
  v_archived boolean;
BEGIN
  IF jsonb_typeof(p_payload) IS DISTINCT FROM 'object'
    OR NOT (p_payload ? 'metric_id')
    OR p_payload->>'metric_id' IS NULL THEN
    RAISE EXCEPTION 'invalid_kpi' USING ERRCODE = 'JL422';
  END IF;

  v_metric_raw := p_payload->>'metric_id';
  IF NOT pg_input_is_valid(v_metric_raw, 'uuid') THEN
    RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
  END IF;
  v_metric_id := v_metric_raw::uuid;

  -- FOR SHARE waits for a concurrent archive so archived metrics never get new KPIs
  SELECT m.archived INTO v_archived
  FROM app.metric_definitions m
  WHERE m.id = v_metric_id
  FOR SHARE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
  END IF;
  IF v_archived THEN
    RAISE EXCEPTION 'metric_archived' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  INSERT INTO app.kpis AS k (metric_id, name, period, agg, target, direction)
  VALUES (
    v_metric_id,
    coalesce(p_payload->>'name', ''),
    p_payload->>'period',
    p_payload->>'agg',
    (p_payload->>'target')::numeric,
    p_payload->>'direction'
  )
  RETURNING k.id, k.metric_id, k.name, k.period, k.agg, k.target, k.direction;
EXCEPTION
  WHEN check_violation OR not_null_violation
    OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION 'invalid_kpi' USING ERRCODE = 'JL422';
END
$$;

GRANT EXECUTE ON FUNCTION app.kpi_create(jsonb) TO journey_api;
