-- Payload: name, started_on, and optionally id (spec 09), active (true), craving_metric_id
-- (null). An id this user already has returns that tracker unchanged.
-- JL409 tracker_exists, id_taken; JL422 date_in_future, unknown_metric, invalid_id.
-- Dropped first so 0008 can extend RETURNS TABLE on an existing 0007 database.
DROP FUNCTION IF EXISTS app.tracker_create(jsonb);

CREATE FUNCTION app.tracker_create(p_payload jsonb)
RETURNS TABLE (
  id uuid, name text, started_on date, active boolean, craving_metric_id uuid
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_craving_raw text;
  v_craving_id uuid;
  v_id uuid := app.client_id(p_payload);
BEGIN
  -- A replay first, before the checks (spec 09). RLS: another user's tracker is not found
  RETURN QUERY
  SELECT t.id, t.name, t.started_on, t.active, t.craving_metric_id
  FROM app.abstinence_trackers t WHERE t.id = v_id;
  IF FOUND THEN
    RETURN;
  END IF;

  IF (p_payload->>'started_on')::date > current_date THEN
    RAISE EXCEPTION 'date_in_future' USING ERRCODE = 'JL422';
  END IF;

  IF p_payload ? 'craving_metric_id' AND p_payload->>'craving_metric_id' IS NOT NULL THEN
    v_craving_raw := p_payload->>'craving_metric_id';
    IF NOT pg_input_is_valid(v_craving_raw, 'uuid') THEN
      RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
    END IF;
    v_craving_id := v_craving_raw::uuid;
    IF NOT EXISTS (SELECT FROM app.metric_definitions m WHERE m.id = v_craving_id) THEN
      RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
    END IF;
  END IF;

  RETURN QUERY
  INSERT INTO app.abstinence_trackers AS t (id, name, started_on, active, craving_metric_id)
  VALUES (
    v_id,
    p_payload->>'name', (p_payload->>'started_on')::date,
    coalesce((p_payload->>'active')::boolean, true),
    v_craving_id
  )
  ON CONFLICT (id) DO NOTHING
  RETURNING t.id, t.name, t.started_on, t.active, t.craving_metric_id;
  IF FOUND THEN
    RETURN;
  END IF;

  -- The id is taken: by this user's attempt committed meanwhile, or by another user
  RETURN QUERY
  SELECT t.id, t.name, t.started_on, t.active, t.craving_metric_id
  FROM app.abstinence_trackers t WHERE t.id = v_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'id_taken' USING ERRCODE = 'JL409';
  END IF;
EXCEPTION
  WHEN unique_violation THEN
    -- Another attempt with this id, by this user, may have committed meanwhile: a key of its
    -- row then clashes first (spec 09)
    RETURN QUERY
    SELECT t.id, t.name, t.started_on, t.active, t.craving_metric_id
    FROM app.abstinence_trackers t WHERE t.id = v_id;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'tracker_exists' USING ERRCODE = 'JL409';
    END IF;
END
$$;

GRANT EXECUTE ON FUNCTION app.tracker_create(jsonb) TO journey_api;
