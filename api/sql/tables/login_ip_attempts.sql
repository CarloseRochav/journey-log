-- Outside tenant RLS, like app.login_attempts: login counts before any tenant is known.
-- The key is the API's HMAC-SHA256 of the client's address (an IPv6 one cut to its /64), with
-- a key the database never holds: a dump cannot be turned back into addresses by trying them.
-- At most 20 failures, oldest first. The row expires 15 minutes after the last of them; with
-- 20 the address is locked until then. A login that succeeds clears nothing here.
CREATE TABLE app.login_ip_attempts (
  ip_hash bytea PRIMARY KEY CHECK (octet_length(ip_hash) = 32),  -- HMAC-SHA256
  failed_at timestamptz[] NOT NULL CHECK (cardinality(failed_at) BETWEEN 1 AND 20),
  expires_at timestamptz NOT NULL
);

CREATE INDEX login_ip_attempts_expires_at_idx ON app.login_ip_attempts (expires_at);
