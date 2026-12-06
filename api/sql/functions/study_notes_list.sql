-- Live notes of a topic, newest note_date first, without bodies. With p_include_subtopics, also
-- those of its subtree, leaving out each archived descendant and everything under it; the topic
-- itself is always included, archived or not. The cursor is {note_date, created_at, id} of the
-- last row of the page before; null is the first page. An unknown topic has no notes.
CREATE OR REPLACE FUNCTION app.study_notes_list(
  p_topic_id uuid, p_include_subtopics boolean, p_cursor jsonb, p_limit integer
)
RETURNS TABLE (
  id uuid, topic_id uuid, topic_path text[], note_date date, title text, minutes int,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  WITH RECURSIVE sub AS (
    SELECT t.id, 1 AS n, ARRAY[t.id] AS seen
    FROM app.study_topics t WHERE t.id = p_topic_id
    UNION ALL
    SELECT c.id, sub.n + 1, sub.seen || c.id
    FROM sub JOIN app.study_topics c ON c.parent_id = sub.id
    WHERE p_include_subtopics
      AND c.archived_at IS NULL
      AND c.id <> ALL (sub.seen)
      AND sub.n <= app.study_max_depth()
  )
  SELECT
    n.id, n.topic_id, app.study_topic_path(n.topic_id), n.note_date, n.title, n.minutes,
    n.created_at, n.updated_at
  FROM app.study_notes n
  WHERE n.topic_id IN (SELECT sub.id FROM sub)
    AND n.deleted_at IS NULL
    AND (
      p_cursor IS NULL
      OR (n.note_date, n.created_at, n.id) < (
        (p_cursor->>'note_date')::date,
        (p_cursor->>'created_at')::timestamptz,
        (p_cursor->>'id')::uuid
      )
    )
  ORDER BY n.note_date DESC, n.created_at DESC, n.id DESC
  LIMIT p_limit
$$;

GRANT EXECUTE ON FUNCTION app.study_notes_list(uuid, boolean, jsonb, integer) TO journey_api;
