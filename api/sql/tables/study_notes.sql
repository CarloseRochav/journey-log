-- Dated notes in your own words under a topic (spec 07). Only app.study_note_save writes their
-- content, so revisions can later be kept inside that one function. deleted_at is the trash.
CREATE TABLE app.study_notes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  topic_id uuid NOT NULL,
  -- A day in the user's time zone
  note_date date NOT NULL CHECK (isfinite(note_date)),
  title text CHECK (char_length(title) BETWEEN 1 AND 200),
  body text NOT NULL CHECK (char_length(body) <= 200000),
  source_label text CHECK (char_length(source_label) BETWEEN 1 AND 200),
  -- http(s) only: a rendered link can never be javascript:
  source_url text CHECK (source_url ~* '^https?://' AND char_length(source_url) <= 2000),
  minutes int CHECK (minutes BETWEEN 0 AND 1440),
  created_at timestamptz NOT NULL DEFAULT now(),
  -- The stale-copy check: an update sends the updated_at it read
  updated_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz,
  -- Derived, so left out of the export and computed again on restore. 'simple' does not stem:
  -- any language works the same, and a word must match whole
  search tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('simple'::regconfig, app.study_unaccent(coalesce(title, ''))), 'A')
    || setweight(to_tsvector('simple'::regconfig, app.study_unaccent(body)), 'B')
  ) STORED,
  UNIQUE (user_id, id),
  -- The topic is always a row of the same user: an FK check ignores RLS
  FOREIGN KEY (user_id, topic_id) REFERENCES app.study_topics (user_id, id)
);

-- app.study_notes_list: newest first, in the order of its cursor. Not partial: it is also the
-- index of the topic foreign key, whose checks must see trashed notes too
CREATE INDEX study_notes_list_idx
  ON app.study_notes (user_id, topic_id, note_date DESC, created_at DESC, id DESC);
-- app.study_notes_trash_list, and the purge
CREATE INDEX study_notes_trash_idx
  ON app.study_notes (user_id, deleted_at DESC, id DESC)
  WHERE deleted_at IS NOT NULL;
CREATE INDEX study_notes_search_idx ON app.study_notes USING gin (search);

ALTER TABLE app.study_notes ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.study_notes FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.study_notes
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
