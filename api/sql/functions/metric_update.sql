-- Payload: any of name, unit, min, max, default_agg, show_on_dashboard. An absent key keeps its
-- value; null clears unit, min and max. Key and kind never change: stored values would change
-- meaning. No row for an unknown metric. JL422 invalid_metric, JL409 values_out_of_range.
-- Migration 0004 applies this file before app.entry_metrics and show_on_dashboard exist: keep it
-- PL/pgSQL, which resolves tables and columns when it runs.
DROP FUNCTION IF EXISTS app.metric_update(uuid, jsonb);

CREATE FUNCTION app.metric_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean, show_on_dashboard boolean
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
    END,
    show_on_dashboard = CASE
      WHEN p_payload ? 'show_on_dashboard' THEN (p_payload->>'show_on_dashboard')::boolean
      ELSE m.show_on_dashboard
    END
  WHERE m.id = p_id
  RETURNING
    m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived,
    m.show_on_dashboard;

  -- A new statement after the update, which waits for values being written: their trigger
  -- reads the definition FOR SHARE. So it sees them, and later ones see the new range.
  IF EXISTS (
    SELECT FROM app.entry_metrics em
    JOIN app.metric_definitions m ON m.user_id = em.user_id AND m.id = em.metric_id
    WHERE em.metric_id = p_id AND (em.value < m.min OR em.value > m.max)
  ) THEN
    RAISE EXCEPTION 'values_out_of_range' USING ERRCODE = 'JL409';
  END IF;
EXCEPTION
  -- The last two: a min or max that is not a number, or too large for numeric
  WHEN check_violation OR not_null_violation
    OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION 'invalid_metric' USING ERRCODE = 'JL422';
END
$$;

GRANT EXECUTE ON FUNCTION app.metric_update(uuid, jsonb) TO journey_api;
