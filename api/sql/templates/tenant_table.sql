-- Statements for a tenant table. Copy them into a file in sql/tables/ and replace
-- __table__; do not read this file from a migration, or a later edit would rewrite history.
--
-- Child tables carry user_id too, and reference their parent with
--   FOREIGN KEY (user_id, parent_id) REFERENCES app.parent (user_id, id)
-- because foreign key checks bypass RLS, and index (user_id, parent_id). To clear the
-- parent on delete, use ON DELETE SET NULL (parent_id): without the column it would
-- null user_id as well. Other unique constraints start with user_id,
-- or they would reveal which values another user has.
CREATE TABLE app.__table__ (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  -- columns go here
  UNIQUE (user_id, id)
);

ALTER TABLE app.__table__ ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.__table__ FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.__table__
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
