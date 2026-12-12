-- Payload: lapse_on, and optionally id (spec 09), note and lapse_time (absent or null:
-- unknown). A date can have several. No row for an unknown tracker. An id this user already
-- has returns that lapse unchanged, voided or not, whatever the tracker.
-- JL409 lapse_before_start, id_taken; JL422 date_in_future, time_in_future, invalid_id.
-- Migration 0006 applies this file before 0012 adds lapse_time: PL/pgSQL resolves the column at
-- runtime, and DROP FUNCTION lets 0012 extend RETURNS TABLE on an existing database.
DROP FUNCTION IF EXISTS app.lapse_create(uuid, jsonb);

CREATE FUNCTION app.lapse_create(p_tracker_id uuid, p_payload jsonb)
RETURNS TABLE (
  id uuid, tracker_id uuid, lapse_on date, lapse_time time, note text,
  created_at timestamptz, voided_at timestamptz, void_reason text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
DECLARE
  v_lapse_on date;
  v_lapse_time time;
  v_id uuid := app.client_id(p_payload);
BEGIN
  -- A replay first, before the checks: the tracker's start may have moved since (spec 09).
  -- RLS: another user's lapse is not found
  RETURN QUERY
  SELECT
    l.id, l.tracker_id, l.lapse_on, l.lapse_time, l.note, l.created_at, l.voided_at,
    l.void_reason
  FROM app.abstinence_lapses l WHERE l.id = v_id;
  IF FOUND THEN
    RETURN;
  END IF;

  v_lapse_on := (p_payload->>'lapse_on')::date;
  v_lapse_time := (p_payload->>'lapse_time')::time(0);
  IF NOT app.lapse_check(p_tracker_id, v_lapse_on, v_lapse_time) THEN
    RETURN;
  END IF;

  BEGIN
    RETURN QUERY
    INSERT INTO app.abstinence_lapses AS l (id, tracker_id, lapse_on, lapse_time, note)
    VALUES (v_id, p_tracker_id, v_lapse_on, v_lapse_time, coalesce(p_payload->>'note', ''))
    ON CONFLICT (id) DO NOTHING
    RETURNING
      l.id, l.tracker_id, l.lapse_on, l.lapse_time, l.note, l.created_at, l.voided_at,
      l.void_reason;
    IF FOUND THEN
      RETURN;
    END IF;
  EXCEPTION
    -- Another attempt with this id, by this user, may have committed meanwhile: its
    -- (user_id, id) then clashes first (spec 09). Read below
    WHEN unique_violation THEN
      NULL;
  END;

  -- The id is taken: by this user's attempt committed meanwhile, or by another user
  RETURN QUERY
  SELECT
    l.id, l.tracker_id, l.lapse_on, l.lapse_time, l.note, l.created_at, l.voided_at,
    l.void_reason
  FROM app.abstinence_lapses l WHERE l.id = v_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'id_taken' USING ERRCODE = 'JL409';
  END IF;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_create(uuid, jsonb) TO journey_api;
