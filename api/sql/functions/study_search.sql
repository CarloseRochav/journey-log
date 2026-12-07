-- Live notes matching a query, best first, at most 50 (spec 07). The query is read as a search
-- engine reads it: quotes for a phrase, "or", and -word. Accents are ignored both ways, as the
-- search column and the query go through the same app.study_unaccent. A query without a word to
-- look for (empty, punctuation only) matches nothing, and so does one the index cannot narrow,
-- which would match almost every note: only -words, or a -word in an "or" (x or -y).
--
-- Without a topic, every live topic: a note under an archived topic, or under an archived
-- ancestor, is hidden with it. With a topic, that topic (archived or not) and its live subtree,
-- as in app.study_notes_list. Another user's topic has no notes, under RLS.
--
-- The snippet is text, not HTML: ts_headline marks each match between chr(2) and chr(3), and
-- those characters are first removed from the body, so only real matches are marked. The parser
-- reads <b> or <!-- --> as markup and ts_headline drops it, so each < is hidden as chr(1) for
-- the call and put back after: a note's text is shown as written. It is cut
-- from the body as written, so a match written with another accent is found but may not be
-- marked (accepted for v1): the headline looks for the query unaccented or as typed. It is
-- computed only for the rows returned: bodies can be long.
CREATE OR REPLACE FUNCTION app.study_search(p_q text, p_topic_id uuid, p_limit integer)
RETURNS TABLE (
  id uuid, topic_id uuid, topic_path text[], note_date date, title text, snippet text,
  rank real
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  WITH RECURSIVE query AS (
    SELECT q.q
    FROM (
      SELECT websearch_to_tsquery('simple'::regconfig, app.study_unaccent(coalesce(p_q, ''))) AS q
    ) q
    -- querytree is 'T' when the index cannot narrow the query: only negations, or one in an OR
    WHERE numnode(q.q) > 0 AND querytree(q.q) <> 'T'
  ),
  visible AS (
    SELECT t.id, 1 AS n, ARRAY[t.id] AS seen
    FROM app.study_topics t
    WHERE CASE
      WHEN p_topic_id IS NULL THEN t.parent_id IS NULL AND t.archived_at IS NULL
      ELSE t.id = p_topic_id
    END
    UNION ALL
    SELECT c.id, visible.n + 1, visible.seen || c.id
    FROM visible JOIN app.study_topics c ON c.parent_id = visible.id
    WHERE c.archived_at IS NULL
      AND c.id <> ALL (visible.seen)
      AND visible.n <= app.study_max_depth()
  ),
  hits AS (
    SELECT n.id, n.topic_id, n.note_date, n.created_at, n.title, n.body,
      ts_rank_cd(n.search, query.q) AS rank, query.q
    FROM app.study_notes n, query
    WHERE n.search @@ query.q
      AND n.deleted_at IS NULL
      AND n.topic_id IN (SELECT visible.id FROM visible)
    ORDER BY rank DESC, n.note_date DESC, n.created_at DESC, n.id DESC
    LIMIT least(greatest(coalesce(p_limit, 50), 0), 50)
  )
  SELECT
    h.id, h.topic_id, app.study_topic_path(h.topic_id), h.note_date, h.title,
    replace(
      ts_headline(
        'simple'::regconfig,
        replace(translate(h.body, chr(1) || chr(2) || chr(3), ''), '<', chr(1)),
        -- Unaccented for a body written without accents, as typed for one written with them
        h.q || websearch_to_tsquery('simple'::regconfig, coalesce(p_q, '')),
        format(
          'StartSel="%s", StopSel="%s", MaxFragments=2, MinWords=8, MaxWords=24,'
          ' FragmentDelimiter=" … "',
          chr(2), chr(3)
        )
      ),
      chr(1), '<'
    ),
    h.rank
  FROM hits h
  ORDER BY h.rank DESC, h.note_date DESC, h.created_at DESC, h.id DESC
$$;

GRANT EXECUTE ON FUNCTION app.study_search(text, uuid, integer) TO journey_api;
