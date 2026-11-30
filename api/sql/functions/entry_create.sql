-- Payload: entry_date, and optionally title, body, tags (an array of names).
-- JL409 entry_exists.
CREATE OR REPLACE FUNCTION app.entry_create(p_payload jsonb)
RETURNS TABLE (
  id uuid, entry_date date, title text, body text, tags text[], metrics jsonb,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_id uuid;
BEGIN
  BEGIN
    INSERT INTO app.entries AS e (entry_date, title, body)
    VALUES (
      (p_payload->>'entry_date')::date,
      coalesce(p_payload->>'title', ''), coalesce(p_payload->>'body', '')
    )
    RETURNING e.id INTO v_id;
  EXCEPTION
    WHEN unique_violation THEN
      RAISE EXCEPTION 'entry_exists' USING ERRCODE = 'JL409';
  END;

  PERFORM app.entry_tags_set(v_id, p_payload->'tags');

  RETURN QUERY SELECT * FROM app.entry_get(v_id);
END
$$;

GRANT EXECUTE ON FUNCTION app.entry_create(jsonb) TO journey_api;
