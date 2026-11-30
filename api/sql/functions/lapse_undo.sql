-- Deletes a lapse created under 60 seconds ago. False for an unknown lapse. JL409 undo_expired.
CREATE OR REPLACE FUNCTION app.lapse_undo(p_id uuid)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
BEGIN
  DELETE FROM app.abstinence_lapses l
  WHERE l.id = p_id AND l.created_at > now() - interval '60 seconds';
  IF FOUND THEN
    RETURN true;
  END IF;

  IF EXISTS (SELECT FROM app.abstinence_lapses l WHERE l.id = p_id) THEN
    RAISE EXCEPTION 'undo_expired' USING ERRCODE = 'JL409';
  END IF;
  RETURN false;
END
$$;

GRANT EXECUTE ON FUNCTION app.lapse_undo(uuid) TO journey_api;
