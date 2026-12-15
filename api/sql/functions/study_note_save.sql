-- The only function that writes a note's content (spec 07): revisions, when added, go here.
-- Payload: topic_id, body, and optionally note_date (today), title, source_label, source_url,
-- minutes. Without id, creates the note, with new_id as its id when given (spec 09): one this
-- user already has returns that note unchanged, trashed or not. With id, replaces it, an
-- absent note_date keeping its value, only if updated_at is the stored one. No row for an
-- unknown note: an update never inserts.
-- JL409 stale_note, topic_archived (a new note in, or a note moved to, an archived topic),
-- id_taken; JL422 unknown_topic, invalid_id.
CREATE OR REPLACE FUNCTION app.study_note_save(p_payload jsonb)
RETURNS TABLE (
  id uuid, topic_id uuid, topic_path text[], note_date date, title text, body text,
  source_label text, source_url text, minutes int,
  created_at timestamptz, updated_at timestamptz, deleted_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_topic_raw text := p_payload->>'topic_id';
  v_id_raw text := p_payload->>'id';
  v_read_raw text := p_payload->>'updated_at';
  v_topic uuid;
  v_id uuid;
  v_chain uuid[];
  v_archived boolean;
  v_old_topic uuid;
  v_old_updated timestamptz;
BEGIN
  IF v_id_raw IS NULL THEN
    v_id := app.client_id(p_payload, 'new_id');
    -- A replay first, before the checks: its topic may be archived since (spec 09).
    -- RLS: another user's note is not found
    IF EXISTS (SELECT FROM app.study_notes n WHERE n.id = v_id) THEN
      RETURN QUERY SELECT * FROM app.study_note_get(v_id);
      RETURN;
    END IF;
  END IF;

  IF v_topic_raw IS NULL OR NOT pg_input_is_valid(v_topic_raw, 'uuid') THEN
    RAISE EXCEPTION 'unknown_topic' USING ERRCODE = 'JL422';
  END IF;
  v_topic := v_topic_raw::uuid;

  -- The topic and its ancestors. RLS: another user's topic is not found
  WITH RECURSIVE up AS (
    SELECT t.id, t.parent_id, t.archived_at, 1 AS n, ARRAY[t.id] AS seen
    FROM app.study_topics t WHERE t.id = v_topic
    UNION ALL
    SELECT p.id, p.parent_id, p.archived_at, up.n + 1, up.seen || p.id
    FROM up JOIN app.study_topics p ON p.id = up.parent_id
    WHERE p.id <> ALL (up.seen) AND up.n <= app.study_max_depth()
  )
  SELECT array_agg(up.id) INTO v_chain FROM up;
  IF v_chain IS NULL THEN
    RAISE EXCEPTION 'unknown_topic' USING ERRCODE = 'JL422';
  END IF;
  -- Locked, then read again: an archive committed meanwhile cannot slip a note past the check
  PERFORM FROM app.study_topics t WHERE t.id = ANY (v_chain) FOR SHARE;
  -- A topic deleted meanwhile (app.study_topic_delete) is gone, not a foreign key error
  IF NOT EXISTS (SELECT FROM app.study_topics t WHERE t.id = v_topic) THEN
    RAISE EXCEPTION 'unknown_topic' USING ERRCODE = 'JL422';
  END IF;
  SELECT coalesce(bool_or(t.archived_at IS NOT NULL), false) INTO v_archived
  FROM app.study_topics t WHERE t.id = ANY (v_chain);

  IF v_id_raw IS NULL THEN
    IF v_archived THEN
      RAISE EXCEPTION 'topic_archived' USING ERRCODE = 'JL409';
    END IF;
    BEGIN
      INSERT INTO app.study_notes AS n (
        id, topic_id, note_date, title, body, source_label, source_url, minutes
      )
      VALUES (
        v_id,
        v_topic,
        coalesce((p_payload->>'note_date')::date, current_date),
        nullif(btrim(p_payload->>'title', E' \t\n\r\f'), ''),
        coalesce(p_payload->>'body', ''),
        nullif(btrim(p_payload->>'source_label', E' \t\n\r\f'), ''),
        nullif(btrim(p_payload->>'source_url', E' \t\n\r\f'), ''),
        (p_payload->>'minutes')::int
      )
      ON CONFLICT (id) DO NOTHING;
    EXCEPTION
      -- Another attempt with this id, by this user, may have committed meanwhile: its
      -- (user_id, id) then clashes first (spec 09). Read below
      WHEN unique_violation THEN
        NULL;
    END;
    -- The id is taken: by this user's attempt committed meanwhile, or by another user
    IF NOT EXISTS (SELECT FROM app.study_notes n WHERE n.id = v_id) THEN
      RAISE EXCEPTION 'id_taken' USING ERRCODE = 'JL409';
    END IF;
  ELSE
    IF NOT pg_input_is_valid(v_id_raw, 'uuid') THEN
      RETURN;
    END IF;
    v_id := v_id_raw::uuid;

    -- Locked, so two saves of one copy cannot both pass the check
    SELECT n.topic_id, n.updated_at INTO v_old_topic, v_old_updated
    FROM app.study_notes n WHERE n.id = v_id
    FOR UPDATE;
    IF NOT FOUND THEN
      RETURN;
    END IF;

    IF v_read_raw IS NULL OR NOT pg_input_is_valid(v_read_raw, 'timestamptz')
      OR v_read_raw::timestamptz <> v_old_updated THEN
      RAISE EXCEPTION 'stale_note' USING ERRCODE = 'JL409';
    END IF;
    IF v_archived AND v_topic <> v_old_topic THEN
      RAISE EXCEPTION 'topic_archived' USING ERRCODE = 'JL409';
    END IF;

    UPDATE app.study_notes n
    SET
      topic_id = v_topic,
      note_date = coalesce((p_payload->>'note_date')::date, n.note_date),
      title = nullif(btrim(p_payload->>'title', E' \t\n\r\f'), ''),
      body = coalesce(p_payload->>'body', ''),
      source_label = nullif(btrim(p_payload->>'source_label', E' \t\n\r\f'), ''),
      source_url = nullif(btrim(p_payload->>'source_url', E' \t\n\r\f'), ''),
      minutes = (p_payload->>'minutes')::int,
      -- Not now(): two saves in one transaction must still differ
      updated_at = clock_timestamp()
    WHERE n.id = v_id;
  END IF;

  RETURN QUERY SELECT * FROM app.study_note_get(v_id);
END
$$;

GRANT EXECUTE ON FUNCTION app.study_note_save(jsonb) TO journey_api;
