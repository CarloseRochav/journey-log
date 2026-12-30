-- The quick log's entry of a date, as app.entry_get. No row when the date has none, whatever
-- entries written by hand it has (spec 13).
CREATE OR REPLACE FUNCTION app.entry_log_get(p_date date)
RETURNS TABLE (
  id uuid, entry_date date, entry_time time, title text, body text, tags text[],
  metrics jsonb,
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT g.*
  FROM app.entries e
  CROSS JOIN LATERAL app.entry_get(e.id) g
  WHERE e.entry_date = p_date AND e.is_day_log
$$;

GRANT EXECUTE ON FUNCTION app.entry_log_get(date) TO journey_api;
