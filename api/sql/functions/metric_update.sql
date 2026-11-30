-- Payload: any of name, unit, min, max, default_agg. An absent key keeps its value; null
-- clears unit, min and max. Key and kind never change: stored values would change meaning.
-- No row for an unknown metric. JL422 invalid_metric.
-- PL/pgSQL, so that what it uses is resolved when it runs.
CREATE OR REPLACE FUNCTION app.metric_update(p_id uuid, p_payload jsonb)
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
  UPDATE app.metric_definitions m
  SET
    name = CASE WHEN p_payload ? 'name' THEN p_payload->>'name' ELSE m.name END,
    unit = CASE WHEN p_payload ? 'unit' THEN coalesce(p_payload->>'unit', '') ELSE m.unit END,
    min = CASE WHEN p_payload ? 'min' THEN (p_payload->>'min')::numeric ELSE m.min END,
    max = CASE WHEN p_payload ? 'max' THEN (p_payload->>'max')::numeric ELSE m.max END,
    default_agg = CASE
      WHEN p_payload ? 'default_agg' THEN p_payload->>'default_agg' ELSE m.default_agg
    END
  WHERE m.id = p_id
  RETURNING m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived;
EXCEPTION
  -- The last two: a min or max that is not a number, or too large for numeric
  WHEN check_violation OR not_null_violation
    OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION 'invalid_metric' USING ERRCODE = 'JL422';
END
$$;

GRANT EXECUTE ON FUNCTION app.metric_update(uuid, jsonb) TO journey_api;
