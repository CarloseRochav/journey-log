-- Days without a lapse: up to today, and the longest run. The day of a lapse is not one, today
-- is. Voided lapses do not count. No row for an unknown tracker.
-- current_date is in the time zone of the user, which the API sets. After a move west, a start
-- or a lapse can be in the future.
-- last_lapse_time: of the last lapse, by the rule of abstinence_runs for the last of a day. Null
-- if that lapse has none, even if an earlier one does. current_minutes: whole minutes from that
-- moment to now; null without a time, or if the moment is after now.
-- Dropped first so 0024 can extend RETURNS TABLE. In plpgsql, which checks columns when it runs:
-- 0006 applies this file before 0012 adds lapse_time.
DROP FUNCTION IF EXISTS app.abstinence_status(uuid);

CREATE FUNCTION app.abstinence_status(p_tracker_id uuid)
RETURNS TABLE (
  started_on date, current_days int, longest_days int, lapses int, last_lapse_on date,
  last_lapse_time time, current_minutes int
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  WITH tracker AS (
    SELECT t.started_on FROM app.abstinence_trackers t WHERE t.id = p_tracker_id
  ),
  lapse AS (
    SELECT l.lapse_on, l.lapse_time, l.created_at, l.id
    FROM app.abstinence_lapses l
    WHERE l.tracker_id = p_tracker_id AND l.voided_at IS NULL
  ),
  last_lapse AS (
    SELECT lapse.lapse_time, localtimestamp - (lapse.lapse_on + lapse.lapse_time) AS elapsed
    FROM lapse
    ORDER BY lapse.lapse_on DESC, lapse.lapse_time DESC NULLS LAST, lapse.created_at DESC,
      lapse.id DESC
    LIMIT 1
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
    (SELECT max(lapse.lapse_on) FROM lapse),
    last_lapse.lapse_time,
    CASE WHEN last_lapse.elapsed >= interval '0'
      THEN floor(extract(epoch FROM last_lapse.elapsed) / 60)
    END::int
  FROM tracker
  LEFT JOIN last_lapse ON true;
END
$$;

GRANT EXECUTE ON FUNCTION app.abstinence_status(uuid) TO journey_api;
