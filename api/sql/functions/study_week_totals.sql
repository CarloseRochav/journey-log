-- Notes and minutes per ISO week (from Monday) that the range touches, oldest first; an empty
-- week is a row of zeros, so a chart has no gaps. Only notes of the range count, also in a first
-- or last week the range cuts. Live notes only, archived topics included, as in app.study_log.
-- JL422 invalid_range.
CREATE OR REPLACE FUNCTION app.study_week_totals(p_from date, p_to date)
RETURNS TABLE (week_start date, notes int, minutes int)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  IF p_from IS NULL OR p_to IS NULL OR NOT isfinite(p_from) OR NOT isfinite(p_to) THEN
    RAISE EXCEPTION 'invalid_range' USING ERRCODE = 'JL422';
  END IF;
  IF p_from > p_to OR p_to - p_from > 1827 THEN
    RAISE EXCEPTION 'invalid_range' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  WITH
  -- timestamp: as timestamptz, a day without midnight would shift the weeks
  week AS (
    SELECT g.start::date AS start
    FROM generate_series(
      date_trunc('week', p_from::timestamp),
      date_trunc('week', p_to::timestamp),
      interval '1 week'
    ) AS g (start)
  ),
  note AS (
    SELECT date_trunc('week', n.note_date::timestamp)::date AS start, n.minutes
    FROM app.study_notes n
    WHERE n.deleted_at IS NULL
      AND n.note_date BETWEEN p_from AND p_to
  )
  SELECT week.start, count(note.start)::int, coalesce(sum(note.minutes), 0)::int
  FROM week
  LEFT JOIN note ON note.start = week.start
  GROUP BY week.start
  ORDER BY week.start;
END
$$;

GRANT EXECUTE ON FUNCTION app.study_week_totals(date, date) TO journey_api;
