CREATE TABLE app.entry_tags (
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  entry_id uuid NOT NULL,
  tag_id uuid NOT NULL,
  PRIMARY KEY (user_id, entry_id, tag_id),
  FOREIGN KEY (user_id, entry_id) REFERENCES app.entries (user_id, id) ON DELETE CASCADE,
  FOREIGN KEY (user_id, tag_id) REFERENCES app.tags (user_id, id)
);

CREATE INDEX entry_tags_tag_id_idx ON app.entry_tags (user_id, tag_id);

ALTER TABLE app.entry_tags ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.entry_tags FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.entry_tags
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
