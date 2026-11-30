-- The tags used by at least one entry
CREATE OR REPLACE FUNCTION app.tags_list()
RETURNS TABLE (name text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT t.name
  FROM app.tags t
  WHERE EXISTS (
    SELECT FROM app.entry_tags et WHERE et.user_id = t.user_id AND et.tag_id = t.id
  )
  ORDER BY t.name
$$;

GRANT EXECUTE ON FUNCTION app.tags_list() TO journey_api;
