-- What was changed in an entry, newest first. Without a limit: an entry changes on one day only
-- (spec 13). Empty for an unknown entry too.
CREATE OR REPLACE FUNCTION app.entry_revisions_list(p_entry_id uuid)
RETURNS TABLE (id uuid, changed_at timestamptz, changes jsonb)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT r.id, r.changed_at, r.changes
  FROM app.entry_revisions r
  WHERE r.entry_id = p_entry_id
  ORDER BY r.changed_at DESC, r.id DESC
$$;

GRANT EXECUTE ON FUNCTION app.entry_revisions_list(uuid) TO journey_api;
