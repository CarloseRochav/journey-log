-- Deletes the user and, by the foreign keys' ON DELETE CASCADE, every row of theirs. Also clears
-- the login failures of the email. False for an unknown email. CLI only, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.user_delete(p_email text)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_id uuid;
BEGIN
  -- Referential actions bypass row security: the cascade reaches every tenant table
  DELETE FROM app.users
  WHERE email = lower(p_email)
  RETURNING id INTO v_id;

  IF v_id IS NULL THEN
    RETURN false;
  END IF;

  -- The same key as in app.login_attempt_start
  DELETE FROM app.login_attempts
  WHERE email_hash = sha256(convert_to(lower(btrim(p_email)), 'UTF8'));

  RETURN true;
END
$$;
