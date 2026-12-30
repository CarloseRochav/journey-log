-- What was changed in an entry, and when (spec 13): one row per save. Written by
-- app.entry_revision_add only; nothing changes or deletes a row but deleting its entry or user.
CREATE TABLE app.entry_revisions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  entry_id uuid NOT NULL,
  -- Not now(), the start of the transaction: of two saves at once, the one that waited for the
  -- entry can have started first
  changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  -- Only the fields that changed, each with its old and new value
  changes jsonb NOT NULL CHECK (jsonb_typeof(changes) = 'object' AND changes <> '{}'),
  UNIQUE (user_id, id),
  FOREIGN KEY (user_id, entry_id) REFERENCES app.entries (user_id, id) ON DELETE CASCADE
);

CREATE INDEX entry_revisions_entry_id_idx
  ON app.entry_revisions (user_id, entry_id, changed_at);

ALTER TABLE app.entry_revisions ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.entry_revisions FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.entry_revisions
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
