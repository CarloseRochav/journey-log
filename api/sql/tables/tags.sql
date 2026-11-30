-- A tag stays when its last entry goes
CREATE TABLE app.tags (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  name text NOT NULL CHECK (name = lower(name) AND name ~ '^\S(.*\S)?$'),
  UNIQUE (user_id, id),
  UNIQUE (user_id, name)
);

ALTER TABLE app.tags ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.tags FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.tags
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
