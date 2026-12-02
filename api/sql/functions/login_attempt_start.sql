-- Counts this attempt as a failure, before its password is verified: counted afterwards,
-- parallel attempts would all pass the check first. False, and nothing counted, while the
-- email is locked. app.session_create clears the failures of a login that succeeds.
CREATE OR REPLACE FUNCTION app.login_attempt_start(p_email text)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_allowed boolean;
BEGIN
  -- The same key as in app.session_create and app.user_set_password.
  -- An unlocked row with 5 failures has expired, so none of the 5 is kept.
  -- now() is the start of the transaction: an attempt that waited for the row can be older
  -- than the last one in it, hence the order and greatest().
  INSERT INTO app.login_attempts AS l (email_hash, failed_at, expires_at)
  VALUES (
    sha256(convert_to(lower(btrim(p_email)), 'UTF8')),
    ARRAY[now()],
    now() + interval '15 minutes'
  )
  ON CONFLICT (email_hash) DO UPDATE
  SET failed_at = ARRAY(
        SELECT f.at FROM unnest(l.failed_at || now()) AS f (at)
        WHERE f.at > now() - interval '15 minutes'
        ORDER BY f.at
      ),
      expires_at = greatest(l.expires_at, now() + interval '15 minutes')
  WHERE NOT (cardinality(l.failed_at) = 5 AND l.expires_at > now())
  RETURNING true INTO v_allowed;

  -- Last, and skipping what another login holds. Pruned first, the row of another email
  -- would be held while the count waits, and two logins could wait for each other.
  WITH expired AS MATERIALIZED (
    SELECT l.email_hash FROM app.login_attempts l
    WHERE l.expires_at <= now()
    FOR UPDATE SKIP LOCKED
  )
  DELETE FROM app.login_attempts l
  USING expired e
  WHERE l.email_hash = e.email_hash;

  RETURN coalesce(v_allowed, false);
END
$$;

GRANT EXECUTE ON FUNCTION app.login_attempt_start(text) TO journey_api;
