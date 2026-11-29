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
