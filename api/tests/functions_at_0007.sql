-- The functions that migration 0008 replaces, as a database at 0007 has them. Never changes.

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

-- Payload: any of name, unit, min, max, default_agg. An absent key keeps its value; null
-- clears unit, min and max. Key and kind never change: stored values would change meaning.
-- No row for an unknown metric. JL422 invalid_metric, JL409 values_out_of_range.
-- Migration 0004 applies this file before app.entry_metrics exists: keep it PL/pgSQL, which
-- resolves the table when it runs.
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

-- Archives or restores. No row for an unknown metric.
CREATE OR REPLACE FUNCTION app.metric_archive(p_id uuid, p_archived boolean)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean
)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  UPDATE app.metric_definitions m
  SET archived = p_archived
  WHERE m.id = p_id
  RETURNING m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived;
$$;

GRANT EXECUTE ON FUNCTION app.metric_archive(uuid, boolean) TO journey_api;

-- By name; the key makes the order of equal names stable
CREATE OR REPLACE FUNCTION app.metrics_list(p_include_archived boolean)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT m.id, m.key, m.name, m.unit, m.kind, m.min, m.max, m.default_agg, m.archived
  FROM app.metric_definitions m
  WHERE p_include_archived OR NOT m.archived
  ORDER BY m.name, m.key
$$;

GRANT EXECUTE ON FUNCTION app.metrics_list(boolean) TO journey_api;

-- By key. Payload: key, and for a new metric what app.metric_define takes; its name defaults to
-- the key in words. For an existing one, kind must not differ, and an absent key keeps its value.
-- JL409 kind_changed, values_out_of_range, key_exists (defined at the same time),
-- JL422 invalid_metric. CLI only, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.metric_upsert(p_payload jsonb)
RETURNS TABLE (
  id uuid, key text, name text, unit text, kind text,
  min numeric, max numeric, default_agg text, archived boolean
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

-- Payload: name, started_on, and optionally active (true).
-- JL409 tracker_exists, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.tracker_create(p_payload jsonb)
RETURNS TABLE (id uuid, name text, started_on date, active boolean)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  IF (p_payload->>'started_on')::date > current_date THEN
    RAISE EXCEPTION 'date_in_future' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  INSERT INTO app.abstinence_trackers AS t (name, started_on, active)
  VALUES (
    p_payload->>'name', (p_payload->>'started_on')::date,
    coalesce((p_payload->>'active')::boolean, true)
  )
  RETURNING t.id, t.name, t.started_on, t.active;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'tracker_exists' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.tracker_create(jsonb) TO journey_api;

-- Payload: any of name, started_on, active. An absent key, or null, keeps its value.
-- No row for an unknown tracker. JL409 tracker_exists, lapse_before_start, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.tracker_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (id uuid, name text, started_on date, active boolean)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_current date;
  v_new date;
BEGIN
  -- Waits for lapses being written: app.lapse_check reads the tracker FOR SHARE
  SELECT t.started_on INTO v_current FROM app.abstinence_trackers t WHERE t.id = p_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  v_new := coalesce((p_payload->>'started_on')::date, v_current);

  -- Not for a start that stays: a new time zone can have put it in the future
  IF v_new <> v_current AND v_new > current_date THEN
    RAISE EXCEPTION 'date_in_future' USING ERRCODE = 'JL422';
  END IF;
  -- A new statement after the lock, so it sees those lapses
  IF EXISTS (
    SELECT FROM app.abstinence_lapses l
    WHERE l.tracker_id = p_id AND l.voided_at IS NULL AND l.lapse_on < v_new
  ) THEN
    RAISE EXCEPTION 'lapse_before_start' USING ERRCODE = 'JL409';
  END IF;

  RETURN QUERY
  UPDATE app.abstinence_trackers t
  SET
    name = coalesce(p_payload->>'name', t.name),
    started_on = v_new,
    active = coalesce((p_payload->>'active')::boolean, t.active)
  WHERE t.id = p_id
  RETURNING t.id, t.name, t.started_on, t.active;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'tracker_exists' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.tracker_update(uuid, jsonb) TO journey_api;

-- Inactive ones too
CREATE OR REPLACE FUNCTION app.trackers_list()
RETURNS TABLE (id uuid, name text, started_on date, active boolean)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT t.id, t.name, t.started_on, t.active
  FROM app.abstinence_trackers t
  ORDER BY t.name
$$;

GRANT EXECUTE ON FUNCTION app.trackers_list() TO journey_api;

-- By name. Payload: name, and what app.tracker_create or app.tracker_update takes.
-- JL409 lapse_before_start, tracker_exists (created at the same time), JL422 date_in_future.
-- CLI only, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.tracker_upsert(p_payload jsonb)
RETURNS TABLE (id uuid, name text, started_on date, active boolean)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_id uuid;
BEGIN
  SELECT t.id INTO v_id FROM app.abstinence_trackers t WHERE t.name = p_payload->>'name';

  IF NOT FOUND THEN
    RETURN QUERY SELECT * FROM app.tracker_create(p_payload);
  ELSE
    RETURN QUERY SELECT * FROM app.tracker_update(v_id, p_payload);
  END IF;
END
$$;
