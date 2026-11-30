-- The starter metrics for the current user; fails without one. Keeps every metric the user
-- already has, as edited. Called by app.user_create, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.metrics_seed()
RETURNS void
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  INSERT INTO app.metric_definitions (key, name, unit, kind, min, max, default_agg)
  VALUES
    ('sleep_hours', 'Sleep hours', 'hours', 'number', 0, 14, 'avg'),
    ('sleep_quality', 'Sleep quality', '', 'scale', 1, 5, 'avg'),
    ('mood', 'Mood', '', 'scale', 1, 5, 'avg'),
    ('energy', 'Energy', '', 'scale', 1, 5, 'avg'),
    ('exercised', 'Exercised', '', 'boolean', 0, 1, 'sum'),
    ('exercise_minutes', 'Exercise minutes', 'minutes', 'duration', NULL, NULL, 'sum'),
    ('deep_work_minutes', 'Deep work minutes', 'minutes', 'duration', NULL, NULL, 'sum')
  ON CONFLICT (user_id, key) DO NOTHING;
$$;
