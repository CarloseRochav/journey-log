-- Goals on top of metrics; hard-deleted when no longer wanted
CREATE TABLE app.kpis (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  metric_id uuid NOT NULL,
  name text NOT NULL DEFAULT '',
  period text NOT NULL CHECK (period IN ('day', 'week', 'month')),
  agg text NOT NULL CHECK (agg IN ('sum', 'avg', 'min', 'max', 'count')),
  -- NaN sorts above everything, so a comparison alone lets it in
  target numeric NOT NULL CHECK (target NOT IN ('NaN', 'Infinity', '-Infinity')),
  direction text NOT NULL CHECK (direction IN ('higher_is_better', 'lower_is_better')),
  UNIQUE (user_id, id),
  FOREIGN KEY (user_id, metric_id) REFERENCES app.metric_definitions (user_id, id)
);

CREATE INDEX kpis_user_metric_idx ON app.kpis (user_id, metric_id);

ALTER TABLE app.kpis ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.kpis FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.kpis
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
