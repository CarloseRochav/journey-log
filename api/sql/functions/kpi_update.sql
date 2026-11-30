-- Payload: any of name, period, agg, target, direction. An absent key keeps its value;
-- null clears name, and is refused for the rest. metric_id never changes.
-- No row for an unknown KPI. JL422 invalid_kpi.
CREATE OR REPLACE FUNCTION app.kpi_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, metric_id uuid, name text, period text, agg text, target numeric, direction text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  IF jsonb_typeof(p_payload) IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'invalid_kpi' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  UPDATE app.kpis k
  SET
    name = CASE WHEN p_payload ? 'name' THEN coalesce(p_payload->>'name', '') ELSE k.name END,
    period = CASE WHEN p_payload ? 'period' THEN p_payload->>'period' ELSE k.period END,
    agg = CASE WHEN p_payload ? 'agg' THEN p_payload->>'agg' ELSE k.agg END,
    target = CASE
      WHEN p_payload ? 'target' THEN (p_payload->>'target')::numeric ELSE k.target
    END,
    direction = CASE
      WHEN p_payload ? 'direction' THEN p_payload->>'direction' ELSE k.direction
    END
  WHERE k.id = p_id
  RETURNING k.id, k.metric_id, k.name, k.period, k.agg, k.target, k.direction;
EXCEPTION
  WHEN check_violation OR not_null_violation
    OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION 'invalid_kpi' USING ERRCODE = 'JL422';
END
$$;

GRANT EXECUTE ON FUNCTION app.kpi_update(uuid, jsonb) TO journey_api;
