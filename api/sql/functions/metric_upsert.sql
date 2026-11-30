-- By key. Payload: key, and for a new metric what app.metric_define takes; its name defaults to
-- the key in words. For an existing one, kind must not differ, and an absent key keeps its value.
-- JL409 kind_changed, values_out_of_range, key_exists (defined at the same time),
-- JL422 invalid_metric. CLI only, as the owner: no grant.
DROP FUNCTION IF EXISTS app.metric_upsert(jsonb);

CREATE FUNCTION app.metric_upsert(p_payload jsonb)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean, show_on_dashboard boolean
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_key text := p_payload->>'key';
  v_id uuid;
  v_kind text;
BEGIN
  SELECT m.id, m.kind INTO v_id, v_kind FROM app.metric_definitions m WHERE m.key = v_key;

  IF NOT FOUND THEN
    RETURN QUERY SELECT * FROM app.metric_define(
      jsonb_build_object('name', upper(left(v_key, 1)) || replace(substr(v_key, 2), '_', ' '))
      || p_payload
    );
    RETURN;
  END IF;

  IF p_payload ? 'kind' AND p_payload->>'kind' IS DISTINCT FROM v_kind THEN
    RAISE EXCEPTION 'kind_changed' USING ERRCODE = 'JL409';
  END IF;
  RETURN QUERY SELECT * FROM app.metric_update(v_id, p_payload);
END
$$;
