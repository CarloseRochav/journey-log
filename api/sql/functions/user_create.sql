-- Payload: email, password_hash, timezone. CLI only, as the owner: no grant.
-- Migration 0003 applies this file before app.metrics_seed exists: keep it PL/pgSQL, which
-- resolves the call when it runs, and use no %ROWTYPE of a later table.
CREATE OR REPLACE FUNCTION app.user_create(p_payload jsonb)
RETURNS uuid
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_id uuid;
  v_previous text := current_setting('app.user_id', true);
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

  -- FORCE RLS binds the owner too. Not a SET clause: that is for the search path alone.
  PERFORM set_config('app.user_id', v_id::text, true);
  PERFORM app.metrics_seed();
  PERFORM set_config('app.user_id', coalesce(v_previous, ''), true);

  RETURN v_id;
END
$$;
