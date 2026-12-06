-- Every topic, ordered for display: depth first, siblings by position. depth: the root is 1.
-- path: the titles from the root to the topic. archived: the topic or an ancestor is. Without
-- p_include_archived, archived ones are left out. note_count: the topic's own live notes;
-- total_note_count: those of the topic and its subtree, leaving out each archived descendant
-- and everything under it, as app.study_notes_list does.
-- The walk carries the ids it has passed and stops on a repeated one, and one level past the
-- limit, so it always ends. A topic it cannot reach from a root (a cycle, or a chain too deep)
-- is data_corrupted: bad data shows up as an error, never as a hung query or a hidden topic.
CREATE OR REPLACE FUNCTION app.study_topics_tree(p_include_archived boolean)
RETURNS TABLE (
  id uuid, parent_id uuid, title text, status text, "position" int, depth int,
  path text[], archived boolean, note_count int, total_note_count int
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_walk jsonb;
BEGIN
  WITH RECURSIVE walk AS (
    SELECT
      t.id, t.parent_id, t.title, t.status, t.position, 1 AS depth,
      ARRAY[t.title] AS path, ARRAY[t.id] AS seen,
      -- Position, then id: depth first even where positions tie
      ARRAY[lpad(t.position::text, 10, '0') || t.id::text] AS sort_key,
      t.archived_at IS NOT NULL AS archived,
      -- The topics whose total counts this one's notes: up to its nearest own archive
      ARRAY[t.id] AS reach
    FROM app.study_topics t
    WHERE t.parent_id IS NULL
    UNION ALL
    SELECT
      c.id, c.parent_id, c.title, c.status, c.position, w.depth + 1,
      w.path || c.title, w.seen || c.id,
      w.sort_key || (lpad(c.position::text, 10, '0') || c.id::text),
      w.archived OR c.archived_at IS NOT NULL,
      CASE WHEN c.archived_at IS NULL THEN w.reach || c.id ELSE ARRAY[c.id] END
    FROM walk w
    JOIN app.study_topics c ON c.parent_id = w.id
    WHERE c.id <> ALL (w.seen) AND w.depth <= app.study_max_depth()
  )
  SELECT coalesce(jsonb_agg(to_jsonb(w) - 'seen' ORDER BY w.sort_key COLLATE "C"), '[]')
  INTO v_walk
  FROM walk w;

  -- RLS: the current user's topics only
  IF jsonb_array_length(v_walk) <> (SELECT count(*) FROM app.study_topics) THEN
    RAISE EXCEPTION 'study_topics_tree: a topic is not reachable from a root'
      USING ERRCODE = 'data_corrupted';
  END IF;

  RETURN QUERY
  WITH r AS (
    SELECT *
    FROM ROWS FROM (
      jsonb_to_recordset(v_walk) AS (
        id uuid, parent_id uuid, title text, status text, position int, depth int,
        path text[], archived boolean, reach uuid[]
      )
    ) WITH ORDINALITY AS r (
      id, parent_id, title, status, position, depth, path, archived, reach, n
    )
  ),
  own AS (
    SELECT sn.topic_id, count(*)::int AS notes
    FROM app.study_notes sn
    WHERE sn.deleted_at IS NULL
    GROUP BY sn.topic_id
  )
  SELECT
    r.id, r.parent_id, r.title, r.status, r.position, r.depth,
    r.path, r.archived, coalesce(o.notes, 0),
    (
      SELECT coalesce(sum(o2.notes), 0)::int
      FROM r r2 JOIN own o2 ON o2.topic_id = r2.id
      WHERE r.id = ANY (r2.reach)
    )
  FROM r LEFT JOIN own o ON o.topic_id = r.id
  WHERE p_include_archived OR NOT r.archived
  ORDER BY r.n;
END
$$;

GRANT EXECUTE ON FUNCTION app.study_topics_tree(boolean) TO journey_api;
