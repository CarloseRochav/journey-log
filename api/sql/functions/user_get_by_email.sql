-- For login: returns the password hash, which is verified in Python
CREATE OR REPLACE FUNCTION app.user_get_by_email(p_email text)
RETURNS TABLE (id uuid, email text, password_hash text, timezone text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT u.id, u.email, u.password_hash, u.timezone
  FROM app.users u
  WHERE u.email = lower(p_email)
$$;

GRANT EXECUTE ON FUNCTION app.user_get_by_email(text) TO journey_api;
