-- Fields, topics and subtopics of the study notes (spec 07): a tree, at most
-- app.study_max_depth() levels. Never deleted: archiving hides a topic and its subtree.
CREATE TABLE app.study_topics (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  -- Null for a root; MATCH SIMPLE lets the composite key through then
  parent_id uuid,
  -- Trimmed of spaces, tabs and line breaks by the functions
  title text NOT NULL
    CHECK (title = btrim(title, E' \t\n\r\f') AND char_length(title) BETWEEN 1 AND 200),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'done')),
  -- Order among siblings, from 0
  position int NOT NULL CHECK (position >= 0),
  archived_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, id),
  -- A parent is always a row of the same user: an FK check ignores RLS
  FOREIGN KEY (user_id, parent_id) REFERENCES app.study_topics (user_id, id)
);

-- Unique among siblings ignoring case, at the root too, and archived siblings count, so a
-- restore never conflicts. Also the index for the children of a topic.
CREATE UNIQUE INDEX study_topics_sibling_title_idx
  ON app.study_topics (user_id, parent_id, lower(title)) NULLS NOT DISTINCT;

ALTER TABLE app.study_topics ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.study_topics FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.study_topics
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
