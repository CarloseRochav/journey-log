-- Learning days (spec 07): days with a live note, archived topics included. Runs of consecutive
-- days by gaps and islands, as in app.metric_streak. The current run ends today or yesterday, so
-- it is not 0 before today's note; days to come do not count. current_date is in the time zone
-- of the user, which the API sets. Always one row: (0, 0, null) without a note.
CREATE OR REPLACE FUNCTION app.study_streak()
RETURNS TABLE (current_days int, longest_days int, last_day date)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  WITH learning AS (
    SELECT DISTINCT n.note_date AS day
    FROM app.study_notes n
    WHERE n.deleted_at IS NULL
      AND n.note_date <= current_date
  ),
  -- Consecutive days have the same distance to their row number
  numbered AS (
    SELECT l.day, l.day - (row_number() OVER (ORDER BY l.day))::int AS island
    FROM learning l
  ),
  run AS (
    SELECT max(n.day) AS last_day, count(*)::int AS days
    FROM numbered n
    GROUP BY n.island
  )
  SELECT
    coalesce((SELECT run.days FROM run WHERE run.last_day >= current_date - 1), 0),
    coalesce((SELECT max(run.days) FROM run), 0),
    (SELECT max(run.last_day) FROM run)
$$;

GRANT EXECUTE ON FUNCTION app.study_streak() TO journey_api;
