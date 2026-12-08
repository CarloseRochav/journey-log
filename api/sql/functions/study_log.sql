-- The study log (spec 07): one row per day of the range with a live note, newest first, with the
-- number of notes and their minutes (a note without minutes adds 0). A trashed note counts
-- nowhere; a note under an archived topic counts, as the study happened. RLS keeps another
-- user's notes out. JL422 invalid_range, as in app.metric_series.
CREATE OR REPLACE FUNCTION app.study_log(p_from date, p_to date)
RETURNS TABLE (day date, notes int, minutes int)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  -- Infinite dates first: they cannot be subtracted. 1827 days are 5 years with two leap days.
  IF p_from IS NULL OR p_to IS NULL OR NOT isfinite(p_from) OR NOT isfinite(p_to) THEN
    RAISE EXCEPTION 'invalid_range' USING ERRCODE = 'JL422';
  END IF;
  IF p_from > p_to OR p_to - p_from > 1827 THEN
    RAISE EXCEPTION 'invalid_range' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  SELECT n.note_date, count(*)::int, coalesce(sum(n.minutes), 0)::int
  FROM app.study_notes n
  WHERE n.deleted_at IS NULL
    AND n.note_date BETWEEN p_from AND p_to
  GROUP BY n.note_date
  ORDER BY n.note_date DESC;
END
$$;

GRANT EXECUTE ON FUNCTION app.study_log(date, date) TO journey_api;
