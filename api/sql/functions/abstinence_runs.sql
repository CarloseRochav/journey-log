-- The runs without a lapse, newest first: the boundaries of abstinence_status (the start, each
-- lapse that is not voided, today), so max(days) is its longest_days and the current run's days
-- its current_days. Several lapses on one day are one boundary: the run before ends at the
-- first of them, the run after begins at the last. Runs of 0 days are not rows, except the
-- current one. Empty for an unknown tracker, and for a start after today.
-- minutes: from the moment a run began to the moment it ended (now, for the current run), when
-- both have a time; the tracker's start has none. current_date and localtimestamp are in the
-- time zone of the user, which the API sets. Boundaries after today (after a move west) are
-- ignored, as in abstinence_status.
CREATE OR REPLACE FUNCTION app.abstinence_runs(p_tracker_id uuid)
RETURNS TABLE (
  started_on date, started_time time, started_by uuid,
  ended_on date, ended_time time, ended_by uuid,
  days int, minutes int, is_current boolean, is_longest boolean
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  WITH tracker AS (
    SELECT t.started_on
    FROM app.abstinence_trackers t
    WHERE t.id = p_tracker_id AND t.started_on <= current_date
  ),
  lapse_day AS (
    SELECT
      l.lapse_on AS day,
      (array_agg(l.id ORDER BY l.lapse_time NULLS FIRST, l.created_at, l.id))[1] AS first_id,
      (array_agg(l.lapse_time ORDER BY l.lapse_time NULLS FIRST, l.created_at, l.id))[1]
        AS first_time,
      (array_agg(l.id ORDER BY l.lapse_time DESC NULLS LAST, l.created_at DESC, l.id DESC))[1]
        AS last_id,
      (array_agg(l.lapse_time ORDER BY l.lapse_time DESC NULLS LAST, l.created_at DESC,
        l.id DESC))[1] AS last_time
    FROM app.abstinence_lapses l
    WHERE l.tracker_id = p_tracker_id AND l.voided_at IS NULL AND l.lapse_on <= current_date
    GROUP BY l.lapse_on
  ),
  -- The days that no run contains. A lapse is never before the start, so the three never meet
  boundary AS (
    SELECT tracker.started_on - 1 AS day, 'start' AS kind,
      NULL::uuid AS first_id, NULL::time AS first_time, NULL::uuid AS last_id,
      NULL::time AS last_time
    FROM tracker
    UNION ALL
    SELECT d.day, 'lapse', d.first_id, d.first_time, d.last_id, d.last_time
    FROM lapse_day d
    WHERE EXISTS (SELECT FROM tracker)
    UNION ALL
    SELECT current_date + 1, 'today', NULL, NULL, NULL, NULL
    FROM tracker
  ),
  run AS (
    SELECT
      b.day, b.kind, b.last_id, b.last_time,
      lead(b.day) OVER w AS next_day,
      lead(b.kind) OVER w AS next_kind,
      lead(b.first_id) OVER w AS next_first_id,
      lead(b.first_time) OVER w AS next_first_time
    FROM boundary b
    WINDOW w AS (ORDER BY b.day)
  ),
  kept AS (
    SELECT
      CASE WHEN r.kind = 'start' THEN r.day + 1 ELSE r.day END AS started_on,
      r.last_time AS started_time,
      r.last_id AS started_by,
      CASE WHEN r.next_kind = 'lapse' THEN r.next_day END AS ended_on,
      r.next_first_time AS ended_time,
      r.next_first_id AS ended_by,
      r.next_day - r.day - 1 AS days,
      CASE
        WHEN r.last_time IS NULL THEN NULL
        WHEN r.next_kind = 'today' THEN localtimestamp
        WHEN r.next_first_time IS NOT NULL THEN r.next_day + r.next_first_time
      END - (r.day + r.last_time) AS elapsed,
      r.next_kind = 'today' AS is_current
    FROM run r
    WHERE r.next_day IS NOT NULL
      AND (r.next_day - r.day - 1 > 0 OR r.next_kind = 'today')
  )
  SELECT
    k.started_on, k.started_time, k.started_by,
    k.ended_on, k.ended_time, k.ended_by,
    k.days,
    -- greatest ignores a null: unknown stays unknown
    CASE WHEN k.elapsed IS NOT NULL THEN greatest(floor(extract(epoch FROM k.elapsed) / 60), 0)
    END::int,
    k.is_current,
    k.days > 0 AND k.days = max(k.days) OVER ()
  FROM kept k
  ORDER BY k.started_on DESC, k.is_current DESC
$$;

GRANT EXECUTE ON FUNCTION app.abstinence_runs(uuid) TO journey_api;
