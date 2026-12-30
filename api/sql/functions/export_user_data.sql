-- Everything of the current user, as one document: the source of every export format. Fails
-- without a current user. Each tenant table is one array of its rows without user_id, so a
-- column added later is exported without a change here; a table added later must be added,
-- which tests/test_export_functions.py checks. Never sessions, login attempts or the password.
CREATE OR REPLACE FUNCTION app.export_user_data()
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_timezone text;
BEGIN
  -- app.users has no RLS: this condition is the isolation
  SELECT u.timezone INTO v_timezone FROM app.users u WHERE u.id = app.current_user_id();
  IF NOT FOUND THEN
    RAISE EXCEPTION 'no current user' USING ERRCODE = 'insufficient_privilege';
  END IF;

  -- The tables below are tenant tables: RLS keeps them to the current user. Text is ordered
  -- by "C", so the order is the same whatever the locale of the server.
  RETURN jsonb_build_object(
    'schema_version', 1,
    'exported_at', now(),
    'timezone', v_timezone,
    'metric_definitions', (
      SELECT coalesce(jsonb_agg(to_jsonb(t) - 'user_id' ORDER BY t.key COLLATE "C"), '[]')
      FROM app.metric_definitions t
    ),
    'entries', (
      SELECT coalesce(
        jsonb_agg(
          to_jsonb(t) - 'user_id'
          ORDER BY t.entry_date, coalesce(t.entry_time, '00:00'), t.id
        ),
        '[]'
      )
      FROM app.entries t
    ),
    'entry_revisions', (
      SELECT coalesce(
        jsonb_agg(to_jsonb(t) - 'user_id' ORDER BY t.entry_id, t.changed_at, t.id), '[]'
      )
      FROM app.entry_revisions t
    ),
    'entry_metrics', (
      SELECT coalesce(jsonb_agg(to_jsonb(t) - 'user_id' ORDER BY t.entry_id, t.metric_id), '[]')
      FROM app.entry_metrics t
    ),
    'tags', (
      SELECT coalesce(jsonb_agg(to_jsonb(t) - 'user_id' ORDER BY t.name COLLATE "C"), '[]')
      FROM app.tags t
    ),
    'entry_tags', (
      SELECT coalesce(jsonb_agg(to_jsonb(t) - 'user_id' ORDER BY t.entry_id, t.tag_id), '[]')
      FROM app.entry_tags t
    ),
    'kpis', (
      SELECT coalesce(jsonb_agg(to_jsonb(t) - 'user_id' ORDER BY t.id), '[]')
      FROM app.kpis t
    ),
    'abstinence_trackers', (
      SELECT coalesce(jsonb_agg(to_jsonb(t) - 'user_id' ORDER BY t.name COLLATE "C", t.id), '[]')
      FROM app.abstinence_trackers t
    ),
    'abstinence_lapses', (
      SELECT coalesce(
        jsonb_agg(
          to_jsonb(t) - 'user_id' ORDER BY t.tracker_id, t.lapse_on, t.created_at, t.id
        ),
        '[]'
      )
      FROM app.abstinence_lapses t
    ),
    -- Topics of one transaction share created_at: roots first among them. Not a tree order:
    -- parent_id gives the tree
    'study_topics', (
      SELECT coalesce(
        jsonb_agg(
          to_jsonb(t) - 'user_id' ORDER BY t.created_at, t.parent_id IS NOT NULL, t.id
        ),
        '[]'
      )
      FROM app.study_topics t
    ),
    -- Trashed ones included: the trash is still your data. search is derived
    'study_notes', (
      SELECT coalesce(
        jsonb_agg(to_jsonb(t) - 'user_id' - 'search' ORDER BY t.created_at, t.id), '[]'
      )
      FROM app.study_notes t
    )
  );
END
$$;

GRANT EXECUTE ON FUNCTION app.export_user_data() TO journey_api;
