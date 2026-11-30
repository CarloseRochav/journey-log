-- A KPI in the period that contains p_at, or today if null: current_date is in the time zone of
-- the user, which the API sets. met and progress are of the value shown, so of a rounded avg,
-- and null without samples. Archived metrics too.
-- No row for an unknown KPI. JL422 invalid_range for an infinite p_at.
CREATE OR REPLACE FUNCTION app.kpi_status(p_kpi_id uuid, p_at date DEFAULT NULL)
RETURNS TABLE (
  kpi_id uuid, metric_id uuid, period text, period_start date, period_end date, agg text,
  value numeric, samples int, target numeric, direction text, met boolean, progress numeric
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT
    k.id, k.metric_id, k.period, p.first_day, p.last_day, k.agg,
    s.value, s.samples, k.target, k.direction,
    CASE k.direction
      WHEN 'higher_is_better' THEN s.value >= k.target
      ELSE s.value <= k.target
    END,
    CASE
      WHEN k.target = 0 THEN NULL
      WHEN k.direction = 'higher_is_better' THEN round(s.value / k.target, 4)
      WHEN s.value > 0 THEN round(k.target / s.value, 4)
    END
  FROM app.kpis k
  -- timestamp: date_trunc would make a date a timestamptz
  CROSS JOIN LATERAL (
    SELECT date_trunc(k.period, coalesce(p_at, current_date)::timestamp) AS first
  ) t
  CROSS JOIN LATERAL (
    SELECT
      t.first::date AS first_day,
      (t.first + ('1 ' || k.period)::interval - interval '1 day')::date AS last_day
  ) p
  -- One row: the range is one bucket
  CROSS JOIN LATERAL app.metric_series(
    k.metric_id, k.period, p.first_day, p.last_day, k.agg
  ) s
  WHERE k.id = p_kpi_id
$$;

GRANT EXECUTE ON FUNCTION app.kpi_status(uuid, date) TO journey_api;
