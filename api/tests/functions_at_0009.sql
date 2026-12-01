-- The functions that migration 0010 replaces, as a database at 0009 has them. Never changes.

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

-- Also ends the user's sessions. False for an unknown email. CLI only, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.user_set_password(p_email text, p_password_hash text)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_id uuid;
BEGIN
  UPDATE app.users SET password_hash = p_password_hash
  WHERE email = lower(p_email)
  RETURNING id INTO v_id;

  IF v_id IS NULL THEN
    RETURN false;
  END IF;

  DELETE FROM app.sessions WHERE user_id = v_id;
  RETURN true;
END
$$;
