-- app.login_attempt_start for a client address: counts this attempt as a failure before its
-- password is verified, and returns false, counting nothing, while the address is locked.
-- The API calls it before app.login_attempt_start, in the same transaction: every login takes
-- the address's row, then the email's, so two logins never deadlock. (One can wait briefly:
-- the rows this prunes stay locked until the commit.)
-- Nothing clears these failures: one valid login must not reset a guessing run.
CREATE OR REPLACE FUNCTION app.login_ip_attempt_start(p_ip_hash bytea)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_allowed boolean;
BEGIN
  -- As in app.login_attempt_start: an unlocked row with 20 failures has expired, and an
  -- attempt that waited for the row can be older than the last one in it.
  INSERT INTO app.login_ip_attempts AS l (ip_hash, failed_at, expires_at)
  VALUES (p_ip_hash, ARRAY[now()], now() + interval '15 minutes')
  ON CONFLICT (ip_hash) DO UPDATE
  SET failed_at = ARRAY(
        SELECT f.at FROM unnest(l.failed_at || now()) AS f (at)
        WHERE f.at > now() - interval '15 minutes'
        ORDER BY f.at
      ),
      expires_at = greatest(l.expires_at, now() + interval '15 minutes')
  WHERE NOT (cardinality(l.failed_at) = 20 AND l.expires_at > now())
  RETURNING true INTO v_allowed;

  -- Last, and skipping what another login holds, as in app.login_attempt_start
  WITH expired AS MATERIALIZED (
    SELECT l.ip_hash FROM app.login_ip_attempts l
    WHERE l.expires_at <= now()
    FOR UPDATE SKIP LOCKED
  )
  DELETE FROM app.login_ip_attempts l
  USING expired e
  WHERE l.ip_hash = e.ip_hash;

  RETURN coalesce(v_allowed, false);
END
$$;

GRANT EXECUTE ON FUNCTION app.login_ip_attempt_start(bytea) TO journey_api;
