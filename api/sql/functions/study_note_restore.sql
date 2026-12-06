-- Takes a note out of the trash, into its topic even if that is archived. No row for an
-- unknown note.
CREATE OR REPLACE FUNCTION app.study_note_restore(p_id uuid)
RETURNS TABLE (
  id uuid, topic_id uuid, topic_path text[], note_date date, title text, body text,
  source_label text, source_url text, minutes int,
  created_at timestamptz, updated_at timestamptz, deleted_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  UPDATE app.study_notes n SET deleted_at = NULL WHERE n.id = p_id;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  RETURN QUERY SELECT * FROM app.study_note_get(p_id);
END
$$;

GRANT EXECUTE ON FUNCTION app.study_note_restore(uuid) TO journey_api;
