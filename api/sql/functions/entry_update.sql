-- Payload as for app.entry_create, without id. Replaces all of it, so an absent title, body or
-- tags becomes empty; but an absent entry_time is kept, and of the metrics only the given ones
-- change. Only while the entry's date is today: current_date is in the time zone of the user,
-- which the API sets. The date itself cannot change (spec 13). What changes goes
-- to the history; without a change, updated_at stays. No row for an unknown entry.
-- JL409 entry_locked; JL422 those of app.entry_metrics_set.
DROP FUNCTION IF EXISTS app.entry_update(uuid, jsonb);

CREATE FUNCTION app.entry_update(p_id uuid, p_payload jsonb)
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
  v_date date;
  v_before jsonb;
BEGIN
  SELECT e.entry_date INTO v_date FROM app.entries e WHERE e.id = p_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  IF v_date <> current_date
    OR (p_payload->>'entry_date')::date IS DISTINCT FROM v_date
  THEN
    RAISE EXCEPTION 'entry_locked' USING ERRCODE = 'JL409';
  END IF;

  -- After the lock: what this save replaces
  SELECT to_jsonb(g) INTO v_before FROM app.entry_get(p_id) g;

  UPDATE app.entries e
  SET
    entry_time = CASE
      WHEN p_payload ? 'entry_time' THEN (p_payload->>'entry_time')::time
      ELSE e.entry_time
    END,
    title = coalesce(p_payload->>'title', ''),
    body = coalesce(p_payload->>'body', '')
  WHERE e.id = p_id;

  PERFORM app.entry_tags_set(p_id, p_payload->'tags');
  IF jsonb_typeof(p_payload->'metrics') = 'object' AND p_payload->'metrics' <> '{}' THEN
    PERFORM app.entry_metrics_set(p_id, p_payload->'metrics');
  END IF;
  PERFORM app.entry_revision_add(p_id, v_before);

  RETURN QUERY SELECT * FROM app.entry_get(p_id);
END
$$;

GRANT EXECUTE ON FUNCTION app.entry_update(uuid, jsonb) TO journey_api;
