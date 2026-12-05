-- The lapse no longer counts. The reason is optional. Again: only the reason changes.
-- No row for an unknown lapse.
-- Migration 0006 applies this file before 0012 adds lapse_time: as in lapse_create.sql.
DROP FUNCTION IF EXISTS app.lapse_void(uuid, text);

CREATE FUNCTION app.lapse_void(p_id uuid, p_reason text)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, lapse_time time, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  UPDATE app.abstinence_lapses l
  SET
    voided_at = coalesce(l.voided_at, now()),
    void_reason = CASE WHEN btrim(p_reason) <> '' THEN p_reason END
  WHERE l.id = p_id
  RETURNING
    l.id, l.tracker_id, l.lapse_on, l.lapse_time, l.note, l.created_at, l.voided_at,
    l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_void(uuid, text) TO journey_api;
