-- Days without a lapse: up to today, and the longest run. The day of a lapse is not one, today
-- is. Voided lapses do not count. No row for an unknown tracker.
-- current_date is in the time zone of the user, which the API sets. After a move west, a start
-- or a lapse can be in the future.
CREATE OR REPLACE FUNCTION app.abstinence_status(p_tracker_id uuid)
RETURNS TABLE (
  started_on date, current_days int, longest_days int, lapses int, last_lapse_on date
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  WITH tracker AS (
    SELECT t.started_on FROM app.abstinence_trackers t WHERE t.id = p_tracker_id
  ),
  lapse AS (
    SELECT l.lapse_on
    FROM app.abstinence_lapses l
    WHERE l.tracker_id = p_tracker_id AND l.voided_at IS NULL
  ),
  -- The days that no run contains
  boundary AS (
    SELECT tracker.started_on - 1 AS day FROM tracker
    UNION ALL
    SELECT lapse.lapse_on FROM lapse
    UNION ALL
    SELECT current_date + 1
  ),
  run AS (
    SELECT lead(b.day) OVER (ORDER BY b.day) - b.day - 1 AS days FROM boundary b
  )
  SELECT
    tracker.started_on,
    -- No boundary before today if the start is two days ahead
    coalesce(current_date - (SELECT max(b.day) FROM boundary b WHERE b.day <= current_date), 0),
    greatest((SELECT max(run.days) FROM run), 0),
    (SELECT count(*) FROM lapse)::int,
    (SELECT max(lapse.lapse_on) FROM lapse)
  FROM tracker
$$;

GRANT EXECUTE ON FUNCTION app.abstinence_status(uuid) TO journey_api;
