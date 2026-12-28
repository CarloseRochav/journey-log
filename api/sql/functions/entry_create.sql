-- Payload: entry_date, and optionally id (spec 09), entry_time, title, body, tags (an array of
-- names), metrics (metric id -> value, as app.entry_metrics_set). An id this user already has returns
-- that entry unchanged, its values included.
-- JL409 entry_exists, id_taken; JL422 invalid_id, and those of app.entry_metrics_set.
DROP FUNCTION IF EXISTS app.entry_create(jsonb);

CREATE FUNCTION app.entry_create(p_payload jsonb)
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
  v_id uuid := app.client_id(p_payload);
  v_inserted uuid;
BEGIN
  -- A replay first (spec 09). RLS: another user's entry is not found
  IF EXISTS (SELECT FROM app.entries e WHERE e.id = v_id) THEN
    RETURN QUERY SELECT * FROM app.entry_get(v_id);
    RETURN;
  END IF;

  BEGIN
    INSERT INTO app.entries AS e (id, entry_date, entry_time, title, body)
    VALUES (
      v_id,
      (p_payload->>'entry_date')::date,
      (p_payload->>'entry_time')::time,
      coalesce(p_payload->>'title', ''), coalesce(p_payload->>'body', '')
    )
    ON CONFLICT (id) DO NOTHING
    RETURNING e.id INTO v_inserted;
  EXCEPTION
    WHEN unique_violation THEN
      -- Another attempt with this id, by this user, may have committed meanwhile: a key of its
      -- row then clashes first (spec 09)
      IF NOT EXISTS (SELECT FROM app.entries e WHERE e.id = v_id) THEN
        RAISE EXCEPTION 'entry_exists' USING ERRCODE = 'JL409';
      END IF;
  END;

  IF v_inserted IS NULL THEN
    -- The id is taken: by this user's attempt committed meanwhile, or by another user
    IF NOT EXISTS (SELECT FROM app.entries e WHERE e.id = v_id) THEN
      RAISE EXCEPTION 'id_taken' USING ERRCODE = 'JL409';
    END IF;
    RETURN QUERY SELECT * FROM app.entry_get(v_id);
    RETURN;
  END IF;

  PERFORM app.entry_tags_set(v_id, p_payload->'tags');
  IF jsonb_typeof(p_payload->'metrics') = 'object' AND p_payload->'metrics' <> '{}' THEN
    PERFORM app.entry_metrics_set(v_id, p_payload->'metrics');
  END IF;

  RETURN QUERY SELECT * FROM app.entry_get(v_id);
END
$$;

GRANT EXECUTE ON FUNCTION app.entry_create(jsonb) TO journey_api;
