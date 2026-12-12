-- Payload: key, name, kind, default_agg, and optionally id (spec 09), unit, min, max,
-- show_on_dashboard (true). An id this user already has returns that metric unchanged.
-- JL409 key_exists, id_taken; JL422 invalid_metric, invalid_id.
-- Dropped first so 0008 can extend RETURNS TABLE on an existing 0007 database.
DROP FUNCTION IF EXISTS app.metric_define(jsonb);

CREATE FUNCTION app.metric_define(p_payload jsonb)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean, show_on_dashboard boolean
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_id uuid := app.client_id(p_payload);
BEGIN
  -- A replay first, archived or not (spec 09). RLS: another user's metric is not found
  RETURN QUERY
  SELECT
    m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived,
    m.show_on_dashboard
  FROM app.metric_definitions m WHERE m.id = v_id;
  IF FOUND THEN
    RETURN;
  END IF;

  RETURN QUERY
  INSERT INTO app.metric_definitions AS m (
    id, key, name, unit, kind, min, max, default_agg, show_on_dashboard
  )
  VALUES (
    v_id, p_payload->>'key', p_payload->>'name', coalesce(p_payload->>'unit', ''),
    p_payload->>'kind', (p_payload->>'min')::numeric, (p_payload->>'max')::numeric,
    p_payload->>'default_agg',
    CASE
      WHEN p_payload ? 'show_on_dashboard' THEN (p_payload->>'show_on_dashboard')::boolean
      ELSE true
    END
  )
  ON CONFLICT (id) DO NOTHING
  RETURNING
    m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived,
    m.show_on_dashboard;
  IF FOUND THEN
    RETURN;
  END IF;

  -- The id is taken: by this user's attempt committed meanwhile, or by another user
  RETURN QUERY
  SELECT
    m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived,
    m.show_on_dashboard
  FROM app.metric_definitions m WHERE m.id = v_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'id_taken' USING ERRCODE = 'JL409';
  END IF;
EXCEPTION
  WHEN unique_violation THEN
    -- Another attempt with this id, by this user, may have committed meanwhile: a key of its
    -- row then clashes first (spec 09)
    RETURN QUERY
    SELECT
      m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived,
      m.show_on_dashboard
    FROM app.metric_definitions m WHERE m.id = v_id;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'key_exists' USING ERRCODE = 'JL409';
    END IF;
  -- The last two: a min or max that is not a number, or too large for numeric
  WHEN check_violation OR not_null_violation
    OR invalid_text_representation OR numeric_value_out_of_range THEN
    RAISE EXCEPTION 'invalid_metric' USING ERRCODE = 'JL422';
END
$$;

GRANT EXECUTE ON FUNCTION app.metric_define(jsonb) TO journey_api;
