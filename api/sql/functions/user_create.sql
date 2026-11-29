-- Payload: email, password_hash, timezone. CLI only, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.user_create(p_payload jsonb)
RETURNS uuid
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_id uuid;
BEGIN
  -- The view lists the server's zone files, and these three are not IANA zones
  IF NOT EXISTS (
    SELECT 1 FROM pg_timezone_names
    WHERE name = p_payload->>'timezone'
      AND name NOT IN ('Factory', 'localtime', 'posixrules')
  ) THEN
    RAISE EXCEPTION 'unknown time zone: %', p_payload->>'timezone'
      USING ERRCODE = 'invalid_parameter_value';
  END IF;

  INSERT INTO app.users (email, password_hash, timezone)
  VALUES (
    lower(p_payload->>'email'), p_payload->>'password_hash', p_payload->>'timezone'
  )
  RETURNING id INTO v_id;

  RETURN v_id;
END
$$;
