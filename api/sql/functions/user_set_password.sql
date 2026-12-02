-- Also ends the user's sessions and clears the login failures of the email. False for an
-- unknown email. CLI only, as the owner: no grant.
-- Migration 0003 applies this file before app.login_attempts exists: keep it PL/pgSQL.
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

  -- The same key as in app.login_attempt_start
  DELETE FROM app.login_attempts
  WHERE email_hash = sha256(convert_to(lower(btrim(p_email)), 'UTF8'));

  RETURN true;
END
$$;
