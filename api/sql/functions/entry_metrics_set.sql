-- Payload: metric id -> value. A number sets, null removes, an absent metric is untouched.
-- Called by app.entry_create, app.entry_update and app.entry_log, as the owner: no grant, or it
-- would go around their check of the date and the history (spec 13). Leaves updated_at to them.
-- No row for an unknown entry. JL422 unknown_metric, metric_archived, invalid_value.
DROP FUNCTION IF EXISTS app.entry_metrics_set(uuid, jsonb);

CREATE FUNCTION app.entry_metrics_set(p_entry_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, entry_date date, entry_time time, title text, body text, tags text[],
  metrics jsonb,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_key text;
  v_value jsonb;
  v_metric_id uuid;
BEGIN
  -- Locked: no value can go between the archived check and the upsert
  PERFORM FROM app.entries e WHERE e.id = p_entry_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  FOR v_key, v_value IN SELECT p.key, p.value FROM jsonb_each(p_payload) p LOOP
    IF NOT pg_input_is_valid(v_key, 'uuid') THEN
      RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
    END IF;
    v_metric_id := v_key::uuid;
    IF NOT EXISTS (SELECT FROM app.metric_definitions m WHERE m.id = v_metric_id) THEN
      RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
    END IF;

    CASE jsonb_typeof(v_value)
      WHEN 'null' THEN
        DELETE FROM app.entry_metrics em
        WHERE em.entry_id = p_entry_id AND em.metric_id = v_metric_id;
      WHEN 'number' THEN
        INSERT INTO app.entry_metrics (entry_id, metric_id, value)
        VALUES (p_entry_id, v_metric_id, v_value::numeric)
        ON CONFLICT (user_id, entry_id, metric_id) DO UPDATE SET value = EXCLUDED.value;
      ELSE
        -- Strings too: 'NaN' is one
        RAISE EXCEPTION 'invalid_value' USING ERRCODE = 'JL422';
    END CASE;
  END LOOP;

  RETURN QUERY SELECT * FROM app.entry_get(p_entry_id);
END
$$;
