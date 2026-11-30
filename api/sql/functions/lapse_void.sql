-- The lapse no longer counts. The reason is optional. Again: only the reason changes.
-- No row for an unknown lapse.
CREATE OR REPLACE FUNCTION app.lapse_void(p_id uuid, p_reason text)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  UPDATE app.abstinence_lapses l
  SET
    voided_at = coalesce(l.voided_at, now()),
    void_reason = CASE WHEN btrim(p_reason) <> '' THEN p_reason END
  WHERE l.id = p_id
  RETURNING l.id, l.tracker_id, l.lapse_on, l.note, l.created_at, l.voided_at, l.void_reason;
$$;

GRANT EXECUTE ON FUNCTION app.lapse_void(uuid, text) TO journey_api;
