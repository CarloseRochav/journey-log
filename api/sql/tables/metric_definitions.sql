-- A metric is archived, never deleted
CREATE TABLE app.metric_definitions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL DEFAULT app.current_user_id() REFERENCES app.users ON DELETE CASCADE,
  key text NOT NULL CHECK (key ~ '^[a-z][a-z0-9_]{0,62}$'),
  name text NOT NULL CHECK (name ~ '\S'),
  unit text NOT NULL DEFAULT '',
  kind text NOT NULL CHECK (kind IN ('number', 'integer', 'boolean', 'scale', 'duration')),
  -- Null is no limit. NaN sorts above everything, so a comparison alone lets it in.
  min numeric CHECK (min NOT IN ('NaN', 'Infinity', '-Infinity')),
  max numeric CHECK (max NOT IN ('NaN', 'Infinity', '-Infinity')),
  default_agg text NOT NULL CHECK (default_agg IN ('sum', 'avg', 'min', 'max', 'count')),
  archived boolean NOT NULL DEFAULT false,
  CHECK (min <= max),
  UNIQUE (user_id, id),
  UNIQUE (user_id, key)
);

ALTER TABLE app.metric_definitions ENABLE ROW LEVEL SECURITY;
-- The owner too, so SECURITY DEFINER functions obey the policy
ALTER TABLE app.metric_definitions FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app.metric_definitions
  USING (user_id = app.current_user_id())
  WITH CHECK (user_id = app.current_user_id());
