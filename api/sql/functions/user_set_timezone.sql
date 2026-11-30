-- Of the current user; fails without one. CLI only, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.user_set_timezone(p_timezone text)
RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
BEGIN
  -- As in app.user_create
  IF NOT EXISTS (
    SELECT 1 FROM pg_timezone_names
    WHERE name = p_timezone AND name NOT IN ('Factory', 'localtime', 'posixrules')
  ) THEN
    RAISE EXCEPTION 'unknown time zone: %', p_timezone
      USING ERRCODE = 'invalid_parameter_value';
  END IF;

  -- app.users has no RLS: this condition is the isolation
  UPDATE app.users SET timezone = p_timezone WHERE id = app.current_user_id();
  IF NOT FOUND THEN
    RAISE EXCEPTION 'no current user' USING ERRCODE = 'insufficient_privilege';
  END IF;
END
$$;
