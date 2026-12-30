-- Ends a save of an entry: compares it with what it was before, a row of app.entry_get as jsonb.
-- With a difference, writes one revision, sets updated_at and returns true. Without one, or for
-- an unknown entry, false, and nothing is written. The caller has locked the entry.
-- changes: {"title": {"from": "A", "to": "B"}, "metrics": {"<metric id>": {"from": 3, "to": null}}}
-- Called by app.entry_update and app.entry_log, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.entry_revision_add(p_entry_id uuid, p_before jsonb)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_after jsonb;
  v_changes jsonb;
  v_metrics jsonb;
BEGIN
  SELECT to_jsonb(g) INTO v_after FROM app.entry_get(p_entry_id) g;
  IF NOT FOUND THEN
    RETURN false;
  END IF;

  SELECT coalesce(
    jsonb_object_agg(f.name, jsonb_build_object('from', p_before->f.name, 'to', v_after->f.name)),
    '{}'
  )
  INTO v_changes
  FROM unnest(ARRAY['entry_time', 'title', 'body', 'tags']) AS f (name)
  WHERE p_before->f.name IS DISTINCT FROM v_after->f.name;

  -- jsonb compares numbers by value: 2 and 2.0 are the same
  SELECT jsonb_object_agg(
    coalesce(b.key, a.key), jsonb_build_object('from', b.value, 'to', a.value)
  )
  INTO v_metrics
  FROM jsonb_each(p_before->'metrics') b
  FULL JOIN jsonb_each(v_after->'metrics') a ON a.key = b.key
  WHERE b.value IS DISTINCT FROM a.value;

  IF v_metrics IS NOT NULL THEN
    v_changes := v_changes || jsonb_build_object('metrics', v_metrics);
  END IF;
  IF v_changes = '{}' THEN
    RETURN false;
  END IF;

  INSERT INTO app.entry_revisions (entry_id, changes) VALUES (p_entry_id, v_changes);
  -- As changed_at: not the start of a transaction that waited for the entry
  UPDATE app.entries e SET updated_at = clock_timestamp() WHERE e.id = p_entry_id;
  RETURN true;
END
$$;
