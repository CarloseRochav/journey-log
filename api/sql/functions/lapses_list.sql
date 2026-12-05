-- Newest first: the voided ones, or the others. Empty for an unknown tracker too.
-- Migration 0006 applies this file before 0012 adds lapse_time: as in lapse_create.sql.
DROP FUNCTION IF EXISTS app.lapses_list(uuid, boolean);

CREATE FUNCTION app.lapses_list(p_tracker_id uuid, p_voided boolean)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, lapse_time time, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  SELECT
    l.id, l.tracker_id, l.lapse_on, l.lapse_time, l.note, l.created_at, l.voided_at,
    l.void_reason
  FROM app.abstinence_lapses l
  WHERE l.tracker_id = p_tracker_id
    AND (l.voided_at IS NOT NULL) = coalesce(p_voided, false)
  ORDER BY l.lapse_on DESC, l.lapse_time DESC NULLS LAST, l.created_at DESC, l.id;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapses_list(uuid, boolean) TO journey_api;
