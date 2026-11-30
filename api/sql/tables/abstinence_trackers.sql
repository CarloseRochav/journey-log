CREATE TABLE app.abstinence_trackers (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  name text NOT NULL CHECK (btrim(name) <> ''),
  -- The first day that counts
  started_on date NOT NULL CHECK (isfinite(started_on)),
  active boolean NOT NULL DEFAULT true,
  UNIQUE (user_id, id),
  UNIQUE (user_id, name)
);

ALTER TABLE app.abstinence_trackers ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.abstinence_trackers FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.abstinence_trackers
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
