-- Deletes an empty topic (spec 07, slice 08): one without a subtopic, archived ones included,
-- and without a note, trashed ones included, so a delete never loses a note. Its siblings close
-- the gap. False for an unknown topic, or another user's under RLS. JL409 topic_not_empty.
--
-- The only function that deletes a topic. It takes the tree's advisory lock, so a create or move
-- under it waits; a note saved meanwhile (study_note_save does not take that lock) is seen by the
-- check once its transaction commits, as the row lock below waits for it, and anything else that
-- slips past is refused by the foreign keys, reported as topic_not_empty.
CREATE OR REPLACE FUNCTION app.study_topic_delete(p_id uuid)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_parent uuid;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('study_topics:' || app.current_user_id(), 0));

  SELECT t.parent_id INTO v_parent FROM app.study_topics t WHERE t.id = p_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN false;
  END IF;

  IF EXISTS (SELECT FROM app.study_topics c WHERE c.parent_id = p_id)
    OR EXISTS (SELECT FROM app.study_notes n WHERE n.topic_id = p_id)
  THEN
    RAISE EXCEPTION 'topic_not_empty' USING ERRCODE = 'JL409';
  END IF;

  BEGIN
    DELETE FROM app.study_topics t WHERE t.id = p_id;
  EXCEPTION WHEN foreign_key_violation THEN
    RAISE EXCEPTION 'topic_not_empty' USING ERRCODE = 'JL409';
  END;

  -- The siblings close the gap, archived ones included, in their order
  UPDATE app.study_topics t
  SET position = s.n
  FROM (
    SELECT o.id, (row_number() OVER (ORDER BY o.position, o.id) - 1)::int AS n
    FROM app.study_topics o
    WHERE o.parent_id IS NOT DISTINCT FROM v_parent
  ) s
  WHERE t.id = s.id AND t.position <> s.n;

  RETURN true;
END
$$;

GRANT EXECUTE ON FUNCTION app.study_topic_delete(uuid) TO journey_api;
