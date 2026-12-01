-- A session for the current user; fails without one (user_id is NOT NULL).
-- Returns when it expires, drops the user's expired sessions, and clears the login failures
-- of the user's email. Only there: no function clears those of any email.
-- Migration 0003 applies this file before app.login_attempts exists: keep it PL/pgSQL, which
-- resolves the table when it runs.
CREATE OR REPLACE FUNCTION app.session_create(p_token_hash bytea)
RETURNS timestamptz
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_expires_at timestamptz;
BEGIN
  DELETE FROM app.sessions s
  WHERE s.user_id = app.current_user_id() AND s.expires_at <= now();

  INSERT INTO app.sessions AS s (user_id, token_hash, expires_at)
  VALUES (app.current_user_id(), p_token_hash, now() + interval '30 days')
  RETURNING s.expires_at INTO v_expires_at;

  -- The same key as in app.login_attempt_start
  DELETE FROM app.login_attempts l
  USING app.users u
  WHERE u.id = app.current_user_id()
    AND l.email_hash = sha256(convert_to(lower(btrim(u.email)), 'UTF8'));

  RETURN v_expires_at;
END
$$;

GRANT EXECUTE ON FUNCTION app.session_create(bytea) TO journey_api;
