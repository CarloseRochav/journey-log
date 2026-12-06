-- The most levels of the topic tree, the root being level 1; notes are not levels. The one
-- place the limit is written, used by app.study_topic_create and app.study_topic_move.
-- Called by them as the owner: no grant.
CREATE OR REPLACE FUNCTION app.study_max_depth()
RETURNS int
LANGUAGE sql IMMUTABLE
SET search_path = app, pg_temp
AS $$
  SELECT 6
$$;

