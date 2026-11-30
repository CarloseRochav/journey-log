-- Payload as for app.entry_create. Replaces all of it: an absent title, body or tags becomes
-- empty. Values are kept. No row for an unknown entry. JL409 entry_exists.
CREATE OR REPLACE FUNCTION app.entry_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, entry_date date, title text, body text, tags text[], metrics jsonb,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  BEGIN
    UPDATE app.entries e
    SET
      entry_date = (p_payload->>'entry_date')::date,
      title = coalesce(p_payload->>'title', ''),
      body = coalesce(p_payload->>'body', ''),
      updated_at = now()
    WHERE e.id = p_id;
  EXCEPTION
    WHEN unique_violation THEN
      RAISE EXCEPTION 'entry_exists' USING ERRCODE = 'JL409';
  END;

  IF NOT FOUND THEN
    RETURN;
  END IF;

  PERFORM app.entry_tags_set(p_id, p_payload->'tags');

  RETURN QUERY SELECT * FROM app.entry_get(p_id);
END
$$;

GRANT EXECUTE ON FUNCTION app.entry_update(uuid, jsonb) TO journey_api;
