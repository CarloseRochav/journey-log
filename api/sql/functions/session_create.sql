-- A session for the current user; fails without one (user_id is NOT NULL).
-- Returns when it expires, and drops the user's expired sessions.
CREATE OR REPLACE FUNCTION app.session_create(p_token_hash bytea)
RETURNS timestamptz
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  DELETE FROM app.sessions
  WHERE user_id = app.current_user_id() AND expires_at <= now();

  INSERT INTO app.sessions (user_id, token_hash, expires_at)
  VALUES (app.current_user_id(), p_token_hash, now() + interval '30 days')
  RETURNING expires_at;
$$;

GRANT EXECUTE ON FUNCTION app.session_create(bytea) TO journey_api;
