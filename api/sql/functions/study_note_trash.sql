-- Moves a note to the trash, keeping an earlier deleted_at, and purges this user's notes
-- trashed more than 30 days ago (spec 07: no scheduler; RLS keeps the purge to this user).
-- No row for an unknown note.
CREATE OR REPLACE FUNCTION app.study_note_trash(p_id uuid)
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
  UPDATE app.study_notes n
  SET deleted_at = coalesce(n.deleted_at, now())
  WHERE n.id = p_id;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  -- Never the note just trashed, even when it was already in the trash that long. Hours, not
  -- days: days follow the session's time zone, and a change to summer time would make one 23
  -- hours long
  DELETE FROM app.study_notes n
  WHERE n.deleted_at < now() - interval '720 hours' AND n.id <> p_id;

  RETURN QUERY SELECT * FROM app.study_note_get(p_id);
END
$$;

GRANT EXECUTE ON FUNCTION app.study_note_trash(uuid) TO journey_api;
