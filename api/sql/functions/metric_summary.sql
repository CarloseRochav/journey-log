-- One row, also without values in the range: samples 0, the rest null.
-- No row for an unknown metric. JL422 invalid_range.
CREATE OR REPLACE FUNCTION app.metric_summary(p_metric_id uuid, p_from date, p_to date)
RETURNS TABLE (
  samples int, total numeric, avg numeric, min numeric, max numeric,
  latest_date date, latest_value numeric
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  IF p_from IS NULL OR p_to IS NULL OR p_from > p_to THEN
    RAISE EXCEPTION 'invalid_range' USING ERRCODE = 'JL422';
  END IF;

  RETURN QUERY
  SELECT
    count(v.value)::int,
    sum(v.value),
    round(avg(v.value), 2),
    min(v.value),
    max(v.value),
    max(v.entry_date),
    -- As app.entries_list orders them. Without values, the one row of the left join is null.
    (
      array_agg(v.value ORDER BY v.entry_date DESC, coalesce(v.entry_time, '00:00') DESC, v.id DESC)
    )[1]
  FROM app.metric_definitions m
  LEFT JOIN (
    SELECT em.user_id, em.metric_id, em.value, e.entry_date, e.entry_time, e.id
    FROM app.entry_metrics em
    JOIN app.entries e ON e.user_id = em.user_id AND e.id = em.entry_id
    WHERE e.entry_date BETWEEN p_from AND p_to
  ) v ON v.user_id = m.user_id AND v.metric_id = m.id
  WHERE m.id = p_metric_id
  GROUP BY m.id;
END
$$;

GRANT EXECUTE ON FUNCTION app.metric_summary(uuid, date, date) TO journey_api;
