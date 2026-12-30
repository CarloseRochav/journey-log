-- Runs of consecutive days that qualify. A value qualifies by p_min_value, or if null by the kind
-- of the metric; a day does when any of its values does, and counts once.
-- The current run ends today or yesterday, so it is not 0 before today is logged. Days to come
-- do not count. current_date is in the time zone of the user, which the API sets.
-- No row for an unknown metric.
CREATE OR REPLACE FUNCTION app.metric_streak(p_metric_id uuid, p_min_value numeric DEFAULT NULL)
RETURNS TABLE (current_days int, longest_days int, last_day date)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  WITH metric AS (
    SELECT m.user_id, m.id, m.kind
    FROM app.metric_definitions m
    WHERE m.id = p_metric_id
  ),
  qualifying AS (
    SELECT DISTINCT e.entry_date AS day
    FROM metric
    JOIN app.entry_metrics em ON em.user_id = metric.user_id AND em.metric_id = metric.id
    JOIN app.entries e ON e.user_id = em.user_id AND e.id = em.entry_id
    WHERE e.entry_date <= current_date
      AND CASE
        WHEN p_min_value IS NOT NULL THEN em.value >= p_min_value
        WHEN metric.kind = 'boolean' THEN em.value = 1
        WHEN metric.kind = 'duration' THEN em.value > 0
        ELSE true
      END
  ),
  -- Consecutive days have the same distance to their row number
  numbered AS (
    SELECT q.day, q.day - (row_number() OVER (ORDER BY q.day))::int AS island
    FROM qualifying q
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
  FROM metric
$$;

GRANT EXECUTE ON FUNCTION app.metric_streak(uuid, numeric) TO journey_api;
