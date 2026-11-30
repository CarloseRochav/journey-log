-- The week (from Monday) or month that contains p_at, and the one before. A null p_at is today:
-- current_date is in the time zone of the user, which the API sets. A null agg is the metric's
-- own. delta and pct_change are of the values shown, so of rounded avgs.
-- No row for an unknown metric. JL422 invalid_bucket, invalid_agg, invalid_range for an
-- infinite p_at.
CREATE OR REPLACE FUNCTION app.period_compare(
  p_metric_id uuid, p_bucket text, p_at date DEFAULT NULL, p_agg text DEFAULT NULL
)
RETURNS TABLE (
  current_start date, current_end date, current_value numeric, current_samples int,
  previous_start date, previous_end date, previous_value numeric, previous_samples int,
  delta numeric, pct_change numeric
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_step interval;
  v_current timestamp;
  v_previous_start date;
  v_current_start date;
  v_current_end date;
BEGIN
  IF p_bucket IS NULL OR p_bucket NOT IN ('week', 'month') THEN
    RAISE EXCEPTION 'invalid_bucket' USING ERRCODE = 'JL422';
  END IF;

  -- timestamp: date_trunc would make a date a timestamptz
  v_step := ('1 ' || p_bucket)::interval;
  v_current := date_trunc(p_bucket, coalesce(p_at, current_date)::timestamp);
  v_previous_start := (v_current - v_step)::date;
  v_current_start := v_current::date;
  v_current_end := (v_current + v_step - interval '1 day')::date;

  -- One row each: each range is one bucket
  RETURN QUERY
  SELECT
    v_current_start, v_current_end, c.value, c.samples,
    v_previous_start, v_current_start - 1, p.value, p.samples,
    c.value - p.value,
    round((c.value - p.value) / abs(nullif(p.value, 0)) * 100, 2)
  FROM app.metric_series(p_metric_id, p_bucket, v_current_start, v_current_end, p_agg) c
  CROSS JOIN app.metric_series(
    p_metric_id, p_bucket, v_previous_start, v_current_start - 1, p_agg
  ) p;
END
$$;

GRANT EXECUTE ON FUNCTION app.period_compare(uuid, text, date, text) TO journey_api;
