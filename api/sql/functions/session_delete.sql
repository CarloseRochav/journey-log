-- Logout. An unknown token is not an error.
CREATE OR REPLACE FUNCTION app.session_delete(p_token_hash bytea)
RETURNS void
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$ DELETE FROM app.sessions WHERE token_hash = p_token_hash $$;

GRANT EXECUTE ON FUNCTION app.session_delete(bytea) TO journey_api;
