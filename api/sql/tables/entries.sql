CREATE TABLE app.entries (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  -- A day in the user's time zone. Finite: app.entries_list bounds it by infinity.
  entry_date date NOT NULL CHECK (isfinite(entry_date)),
  title text NOT NULL DEFAULT '',
  body text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, id),
  UNIQUE (user_id, entry_date)
);

ALTER TABLE app.entries ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.entries FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.entries
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
