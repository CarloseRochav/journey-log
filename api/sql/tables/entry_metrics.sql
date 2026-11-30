-- Values are checked against their metric by the trigger in functions/entry_metrics_check.sql
CREATE TABLE app.entry_metrics (
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  entry_id uuid NOT NULL,
  metric_id uuid NOT NULL,
  -- NaN sorts above everything, so a comparison alone lets it in
  value numeric NOT NULL CHECK (value NOT IN ('NaN', 'Infinity', '-Infinity')),
  PRIMARY KEY (user_id, entry_id, metric_id),
  FOREIGN KEY (user_id, entry_id) REFERENCES app.entries (user_id, id) ON DELETE CASCADE,
  FOREIGN KEY (user_id, metric_id) REFERENCES app.metric_definitions (user_id, id)
);

CREATE INDEX entry_metrics_metric_id_idx ON app.entry_metrics (user_id, metric_id);

ALTER TABLE app.entry_metrics ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.entry_metrics FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.entry_metrics
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
