-- A lapse is voided, not deleted, except by app.lapse_undo. A date can have several.
CREATE TABLE app.abstinence_lapses (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  tracker_id uuid NOT NULL,
  lapse_on date NOT NULL CHECK (isfinite(lapse_on)),
  note text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  voided_at timestamptz,
  void_reason text,
  CHECK (void_reason IS NULL OR voided_at IS NOT NULL),
  UNIQUE (user_id, id),
  FOREIGN KEY (user_id, tracker_id) REFERENCES app.abstinence_trackers (user_id, id)
);

CREATE INDEX abstinence_lapses_tracker_id_idx
  ON app.abstinence_lapses (user_id, tracker_id, lapse_on);

ALTER TABLE app.abstinence_lapses ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.abstinence_lapses FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.abstinence_lapses
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
