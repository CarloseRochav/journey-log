-- Replaces the tags of an entry. Names are trimmed and lowercased; blank ones are dropped.
-- Called by app.entry_create and app.entry_update, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.entry_tags_set(p_entry_id uuid, p_tags jsonb)
RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_names text[] := ARRAY(
    SELECT DISTINCT n.name
    FROM jsonb_array_elements_text(nullif(p_tags, 'null')) AS raw (name),
      lower(regexp_replace(raw.name, '^\s+|\s+$', '', 'g')) AS n (name)
    WHERE n.name <> ''
    ORDER BY n.name
  );
BEGIN
  -- In the order of their names, so that two saves cannot wait for each other
  INSERT INTO app.tags (name)
  SELECT n.name FROM unnest(v_names) WITH ORDINALITY AS n (name, place) ORDER BY n.place
  ON CONFLICT (user_id, name) DO NOTHING;

  DELETE FROM app.entry_tags et
  USING app.tags t
  WHERE et.entry_id = p_entry_id
    AND t.user_id = et.user_id
    AND t.id = et.tag_id
    AND t.name <> ALL (v_names);

  -- A statement after the insert, so it sees a tag that another transaction inserted first
  INSERT INTO app.entry_tags (entry_id, tag_id)
  SELECT p_entry_id, t.id FROM app.tags t WHERE t.name = ANY (v_names)
  ON CONFLICT DO NOTHING;
END
$$;
