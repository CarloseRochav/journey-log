-- The functions that migration 0012 replaces, as a database at 0011 has them. Never changes.

-- Whether the tracker exists and may have a lapse on this day. False for an unknown tracker.
-- JL409 lapse_before_start, JL422 date_in_future. Called by the lapse functions, as the owner:
-- no grant. Lock order: the lapse, then its tracker.
CREATE OR REPLACE FUNCTION app.lapse_check(p_tracker_id uuid, p_lapse_on date)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_started_on date;
BEGIN
  -- Locked against app.tracker_update until this transaction ends
  SELECT t.started_on INTO v_started_on
  FROM app.abstinence_trackers t
  WHERE t.id = p_tracker_id
  FOR SHARE;

  IF NOT FOUND THEN
    RETURN false;
  END IF;

  IF p_lapse_on < v_started_on THEN
    RAISE EXCEPTION 'lapse_before_start' USING ERRCODE = 'JL409';
  END IF;
  -- current_date: in the time zone of the user, which the API sets
  IF p_lapse_on > current_date THEN
    RAISE EXCEPTION 'date_in_future' USING ERRCODE = 'JL422';
  END IF;
  RETURN true;
END
$$;

-- Payload: lapse_on, and optionally note. A date can have several.
-- No row for an unknown tracker. JL409 lapse_before_start, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.lapse_create(p_tracker_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_lapse_on date := (p_payload->>'lapse_on')::date;
BEGIN
  IF NOT app.lapse_check(p_tracker_id, v_lapse_on) THEN
    RETURN;
  END IF;

  RETURN QUERY
  INSERT INTO app.abstinence_lapses AS l (tracker_id, lapse_on, note)
  VALUES (p_tracker_id, v_lapse_on, coalesce(p_payload->>'note', ''))
  RETURNING l.id, l.tracker_id, l.lapse_on, l.note, l.created_at, l.voided_at, l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_create(uuid, jsonb) TO journey_api;

-- Payload: any of lapse_on, note. An absent key, or null, keeps its value. Voided ones too.
-- No row for an unknown lapse. JL409 lapse_before_start, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.lapse_update(p_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_lapse record;
  v_new date;
BEGIN
  SELECT l.tracker_id, l.lapse_on INTO v_lapse
  FROM app.abstinence_lapses l
  WHERE l.id = p_id
  FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  v_new := coalesce((p_payload->>'lapse_on')::date, v_lapse.lapse_on);

  -- Not for a date that stays: the start can have passed a voided lapse, and a new time zone
  -- can have put the date in the future
  IF v_new <> v_lapse.lapse_on THEN
    PERFORM app.lapse_check(v_lapse.tracker_id, v_new);
  END IF;

  RETURN QUERY
  UPDATE app.abstinence_lapses l
  SET lapse_on = v_new, note = coalesce(p_payload->>'note', l.note)
  WHERE l.id = p_id
  RETURNING l.id, l.tracker_id, l.lapse_on, l.note, l.created_at, l.voided_at, l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_update(uuid, jsonb) TO journey_api;

-- The lapse no longer counts. The reason is optional. Again: only the reason changes.
-- No row for an unknown lapse.
CREATE OR REPLACE FUNCTION app.lapse_void(p_id uuid, p_reason text)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  UPDATE app.abstinence_lapses l
  SET
    voided_at = coalesce(l.voided_at, now()),
    void_reason = CASE WHEN btrim(p_reason) <> '' THEN p_reason END
  WHERE l.id = p_id
  RETURNING l.id, l.tracker_id, l.lapse_on, l.note, l.created_at, l.voided_at, l.void_reason;
$$;

GRANT EXECUTE ON FUNCTION app.lapse_void(uuid, text) TO journey_api;

-- The lapse counts again. One that was not voided stays as it is.
-- No row for an unknown lapse. JL409 lapse_before_start, JL422 date_in_future.
CREATE OR REPLACE FUNCTION app.lapse_unvoid(p_id uuid)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_lapse record;
BEGIN
  SELECT l.tracker_id, l.lapse_on, l.voided_at INTO v_lapse
  FROM app.abstinence_lapses l
  WHERE l.id = p_id
  FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  -- The start can have passed a voided lapse
  IF v_lapse.voided_at IS NOT NULL THEN
    PERFORM app.lapse_check(v_lapse.tracker_id, v_lapse.lapse_on);
  END IF;

  RETURN QUERY
  UPDATE app.abstinence_lapses l
  SET voided_at = NULL, void_reason = NULL
  WHERE l.id = p_id
  RETURNING l.id, l.tracker_id, l.lapse_on, l.note, l.created_at, l.voided_at, l.void_reason;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_unvoid(uuid) TO journey_api;

-- Newest first: the voided ones, or the others. Empty for an unknown tracker too.
CREATE OR REPLACE FUNCTION app.lapses_list(p_tracker_id uuid, p_voided boolean)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT l.id, l.tracker_id, l.lapse_on, l.note, l.created_at, l.voided_at, l.void_reason
  FROM app.abstinence_lapses l
  WHERE l.tracker_id = p_tracker_id
    AND (l.voided_at IS NOT NULL) = coalesce(p_voided, false)
  ORDER BY l.lapse_on DESC, l.created_at DESC, l.id
$$;

GRANT EXECUTE ON FUNCTION app.lapses_list(uuid, boolean) TO journey_api;
