-- Payload: key, name, kind, default_agg, and optionally unit, min, max.
-- JL409 key_exists, JL422 invalid_metric.
CREATE OR REPLACE FUNCTION app.metric_define(p_payload jsonb)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  INSERT INTO app.metric_definitions AS m (key, name, unit, kind, min, max, default_agg)
  VALUES (
    p_payload->>'key', p_payload->>'name', coalesce(p_payload->>'unit', ''),
    p_payload->>'kind', (p_payload->>'min')::numeric, (p_payload->>'max')::numeric,
    p_payload->>'default_agg'
  )
  RETURNING m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'key_exists' USING ERRCODE = 'JL409';
  -- The last two: a min or max that is not a number, or too large for numeric
  WHEN check_violation OR not_null_violation
    OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION 'invalid_metric' USING ERRCODE = 'JL422';
END
$$;

GRANT EXECUTE ON FUNCTION app.metric_define(jsonb) TO journey_api;
