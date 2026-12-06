-- Moves a topic, with its subtree, under p_parent_id (null: to the root) at p_position among
-- its new siblings: clamped to 0..their number, null for last. Both sibling lists are
-- renumbered from 0. No row for an unknown topic.
-- JL409 duplicate_topic_title, JL422 unknown_topic, topic_cycle, topic_too_deep.
CREATE OR REPLACE FUNCTION app.study_topic_move(p_id uuid, p_parent_id uuid, p_position int)
RETURNS TABLE (
  id uuid, parent_id uuid, title text, status text, "position" int,
  archived_at timestamptz, created_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_old_parent uuid;
  v_parent_depth int := 0;
  v_height int;
  v_position int;
  v_cycle boolean;
BEGIN
  -- Changes of the tree's shape run one after another, per user: two crossed moves would
  -- otherwise each see the old tree and make a cycle together (spec 07)
  PERFORM pg_advisory_xact_lock(hashtextextended('study_topics:' || app.current_user_id(), 0));

  SELECT t.parent_id INTO v_old_parent FROM app.study_topics t WHERE t.id = p_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  IF p_parent_id IS NOT NULL THEN
    -- The new parent's ancestors, itself first. RLS: another user's is not found
    WITH RECURSIVE up AS (
      SELECT t.id, t.parent_id, 1 AS n, ARRAY[t.id] AS seen
      FROM app.study_topics t WHERE t.id = p_parent_id
      UNION ALL
      SELECT p.id, p.parent_id, up.n + 1, up.seen || p.id
      FROM up JOIN app.study_topics p ON p.id = up.parent_id
      WHERE p.id <> ALL (up.seen) AND up.n <= app.study_max_depth()
    )
    SELECT max(up.n), coalesce(bool_or(up.id = p_id), false)
    INTO v_parent_depth, v_cycle
    FROM up;

    IF v_parent_depth IS NULL THEN
      RAISE EXCEPTION 'unknown_topic' USING ERRCODE = 'JL422';
    END IF;
    -- Under itself or a descendant: the topic is among the new parent's ancestors
    IF v_cycle THEN
      RAISE EXCEPTION 'topic_cycle' USING ERRCODE = 'JL422';
    END IF;
  END IF;

  -- The moved subtree's height, the topic itself being 1
  WITH RECURSIVE down AS (
    SELECT t.id, 1 AS h, ARRAY[t.id] AS seen FROM app.study_topics t WHERE t.id = p_id
    UNION ALL
    SELECT c.id, down.h + 1, down.seen || c.id
    FROM down JOIN app.study_topics c ON c.parent_id = down.id
    WHERE c.id <> ALL (down.seen) AND down.h <= app.study_max_depth()
  )
  SELECT max(down.h) INTO v_height FROM down;

  IF v_parent_depth + v_height > app.study_max_depth() THEN
    RAISE EXCEPTION 'topic_too_deep' USING ERRCODE = 'JL422';
  END IF;

  UPDATE app.study_topics t SET parent_id = p_parent_id WHERE t.id = p_id;

  -- The old list closes its gap
  IF v_old_parent IS DISTINCT FROM p_parent_id THEN
    UPDATE app.study_topics t
    SET position = s.n
    FROM (
      SELECT o.id, (row_number() OVER (ORDER BY o.position, o.id) - 1)::int AS n
      FROM app.study_topics o
      WHERE o.parent_id IS NOT DISTINCT FROM v_old_parent AND o.id <> p_id
    ) s
    WHERE t.id = s.id AND t.position <> s.n;
  END IF;

  -- The new list makes room at the position
  SELECT count(*)::int INTO v_position FROM app.study_topics o
  WHERE o.parent_id IS NOT DISTINCT FROM p_parent_id AND o.id <> p_id;
  v_position := least(greatest(coalesce(p_position, v_position), 0), v_position);

  UPDATE app.study_topics t
  SET position = CASE WHEN s.n < v_position THEN s.n ELSE s.n + 1 END
  FROM (
    SELECT o.id, (row_number() OVER (ORDER BY o.position, o.id) - 1)::int AS n
    FROM app.study_topics o
    WHERE o.parent_id IS NOT DISTINCT FROM p_parent_id AND o.id <> p_id
  ) s
  WHERE t.id = s.id;

  RETURN QUERY
  UPDATE app.study_topics t
  SET position = v_position
  WHERE t.id = p_id
  RETURNING t.id, t.parent_id, t.title, t.status, t.position, t.archived_at, t.created_at;
EXCEPTION
  WHEN unique_violation THEN
    RAISE EXCEPTION 'duplicate_topic_title' USING ERRCODE = 'JL409';
END
$$;

GRANT EXECUTE ON FUNCTION app.study_topic_move(uuid, uuid, int) TO journey_api;
