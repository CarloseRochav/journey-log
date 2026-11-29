-- The user of an unexpired session, or no row. Use extends the session to 30 days from
-- now, at most once an hour so that most requests do not write.
CREATE OR REPLACE FUNCTION app.session_get(p_token_hash bytea)
RETURNS TABLE (id uuid, email text, timezone text)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  UPDATE app.sessions s
  SET last_seen_at = now(), expires_at = now() + interval '30 days'
  WHERE s.token_hash = p_token_hash
    AND s.expires_at > now()
    AND s.last_seen_at < now() - interval '1 hour';

  SELECT u.id, u.email, u.timezone
  FROM app.sessions s
  JOIN app.users u ON u.id = s.user_id
  WHERE s.token_hash = p_token_hash AND s.expires_at > now();
$$;

GRANT EXECUTE ON FUNCTION app.session_get(bytea) TO journey_api;
