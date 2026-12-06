-- The titles from the root to a topic, archived ones included; null for an unknown topic. The
-- walk stops on a repeated id and one level past the limit, so it always ends.
-- Called by the note functions as the owner: no grant.
CREATE OR REPLACE FUNCTION app.study_topic_path(p_topic_id uuid)
RETURNS text[]
LANGUAGE sql STABLE
SET search_path = app, pg_temp
AS $$
  WITH RECURSIVE up AS (
    SELECT t.id, t.parent_id, t.title, 1 AS n, ARRAY[t.id] AS seen
    FROM app.study_topics t WHERE t.id = p_topic_id
    UNION ALL
    SELECT p.id, p.parent_id, p.title, up.n + 1, up.seen || p.id
    FROM up JOIN app.study_topics p ON p.id = up.parent_id
    WHERE p.id <> ALL (up.seen) AND up.n <= app.study_max_depth()
  )
  SELECT array_agg(up.title ORDER BY up.n DESC) FROM up
$$;
