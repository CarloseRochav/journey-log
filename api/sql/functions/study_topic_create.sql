-- Payload: title, and optionally id (spec 09), parent_id (null for a root) and status
-- ('active'). Placed last among its siblings, archived ones included. An id this user already
-- has returns that topic unchanged, archived or not.
-- JL409 duplicate_topic_title, id_taken; JL422 unknown_topic, topic_too_deep, invalid_id.
CREATE OR REPLACE FUNCTION app.study_topic_create(p_payload jsonb)
RETURNS TABLE (
  id uuid, parent_id uuid, title text, status text, "position" int,
  archived_at timestamptz, created_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_parent_raw text := p_payload->>'parent_id';
  v_parent uuid;
  v_parent_depth int := 0;
  v_id uuid := app.client_id(p_payload);
BEGIN
  -- A replay first, before the checks and the lock (spec 09). RLS: another user's topic is
  -- not found
  RETURN QUERY
  SELECT t.id, t.parent_id, t.title, t.status, t.position, t.archived_at, t.created_at
  FROM app.study_topics t WHERE t.id = v_id;
  IF FOUND THEN
    RETURN;
  END IF;

  -- Changes of the tree's shape run one after another, per user (spec 07)
  PERFORM pg_advisory_xact_lock(hashtextextended('study_topics:' || app.current_user_id(), 0));

  IF v_parent_raw IS NOT NULL THEN
    IF NOT pg_input_is_valid(v_parent_raw, 'uuid') THEN
      RAISE EXCEPTION 'unknown_topic' USING ERRCODE = 'JL422';
    END IF;
    v_parent := v_parent_raw::uuid;
    -- The parent's level: its ancestors, then itself. RLS: another user's is not found
    WITH RECURSIVE up AS (
      SELECT t.id, t.parent_id, 1 AS n, ARRAY[t.id] AS seen
      FROM app.study_topics t WHERE t.id = v_parent
      UNION ALL
      SELECT p.id, p.parent_id, up.n + 1, up.seen || p.id
      FROM up JOIN app.study_topics p ON p.id = up.parent_id
      WHERE p.id <> ALL (up.seen) AND up.n <= app.study_max_depth()
    )
    SELECT max(up.n) INTO v_parent_depth FROM up;
    IF v_parent_depth IS NULL THEN
      RAISE EXCEPTION 'unknown_topic' USING ERRCODE = 'JL422';
    END IF;
  END IF;

  IF v_parent_depth + 1 > app.study_max_depth() THEN
    RAISE EXCEPTION 'topic_too_deep' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  INSERT INTO app.study_topics AS t (id, parent_id, title, status, position)
  VALUES (
    v_id,
    v_parent,
    btrim(p_payload->>'title', E' \t\n\r\f'),
    coalesce(p_payload->>'status', 'active'),
    (
      SELECT coalesce(max(s.position) + 1, 0) FROM app.study_topics s
      WHERE s.parent_id IS NOT DISTINCT FROM v_parent
    )
  )
  ON CONFLICT (id) DO NOTHING
  RETURNING t.id, t.parent_id, t.title, t.status, t.position, t.archived_at, t.created_at;
  IF FOUND THEN
    RETURN;
  END IF;

  -- The id is taken: by this user's attempt committed meanwhile, or by another user
  RETURN QUERY
  SELECT t.id, t.parent_id, t.title, t.status, t.position, t.archived_at, t.created_at
  FROM app.study_topics t WHERE t.id = v_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'id_taken' USING ERRCODE = 'JL409';
  END IF;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'duplicate_topic_title' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.study_topic_create(jsonb) TO journey_api;
