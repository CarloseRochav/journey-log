-- One row per day, week (from Monday) or month that the range touches; an empty one has a null
-- value, also for count. Only values of the range count. A null agg is the metric's own.
-- No row for an unknown metric. JL422 invalid_bucket, invalid_range, invalid_agg.
CREATE OR REPLACE FUNCTION app.metric_series(
  p_metric_id uuid, p_bucket text, p_from date, p_to date, p_agg text DEFAULT NULL
)
RETURNS TABLE (bucket_start date, value numeric, samples int)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  IF p_bucket IS NULL OR p_bucket NOT IN ('day', 'week', 'month') THEN
    RAISE EXCEPTION 'invalid_bucket' USING ERRCODE = 'JL422';
  END IF;

  -- Infinite dates first: they cannot be subtracted. 1827 days are 5 years with two leap days.
  IF p_from IS NULL OR p_to IS NULL OR NOT isfinite(p_from) OR NOT isfinite(p_to) THEN
    RAISE EXCEPTION 'invalid_range' USING ERRCODE = 'JL422';
  END IF;
  IF p_from > p_to OR p_to - p_from > 1827 THEN
    RAISE EXCEPTION 'invalid_range' USING ERRCODE = 'JL422';
  END IF;

  IF p_agg NOT IN ('sum', 'avg', 'min', 'max', 'count') THEN
    RAISE EXCEPTION 'invalid_agg' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  WITH metric AS (
    SELECT m.user_id, m.id, coalesce(p_agg, m.default_agg) AS agg
    FROM app.metric_definitions m
    WHERE m.id = p_metric_id
  ),
  -- timestamp: as timestamptz, a day without midnight would shift the buckets
  bucket AS (
    SELECT metric.agg, g.start::date AS start
    FROM metric
    CROSS JOIN generate_series(
      date_trunc(p_bucket, p_from::timestamp),
      date_trunc(p_bucket, p_to::timestamp),
      ('1 ' || p_bucket)::interval
    ) AS g (start)
  ),
  val AS (
    SELECT date_trunc(p_bucket, e.entry_date::timestamp)::date AS start, em.value
    FROM metric
    JOIN app.entry_metrics em ON em.user_id = metric.user_id AND em.metric_id = metric.id
    JOIN app.entries e ON e.user_id = em.user_id AND e.id = em.entry_id
    WHERE e.entry_date BETWEEN p_from AND p_to
  )
  SELECT
    bucket.start,
    CASE bucket.agg
      WHEN 'sum' THEN sum(val.value)
      WHEN 'avg' THEN round(avg(val.value), 2)
      WHEN 'min' THEN min(val.value)
      WHEN 'max' THEN max(val.value)
      WHEN 'count' THEN nullif(count(val.value), 0)
    END,
    count(val.value)::int
  FROM bucket
  LEFT JOIN val ON val.start = bucket.start
  GROUP BY bucket.start, bucket.agg
  ORDER BY bucket.start;
END
$$;

GRANT EXECUTE ON FUNCTION app.metric_series(uuid, text, date, date, text) TO journey_api;
