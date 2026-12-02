-- Outside tenant RLS: login counts before any tenant is known, also for unknown emails.
-- At most 5 failures, oldest first. The row expires 15 minutes after the last of them; with
-- 5 the email is locked until then.
CREATE TABLE app.login_attempts (
  email_hash bytea PRIMARY KEY CHECK (octet_length(email_hash) = 32),  -- SHA-256
  failed_at timestamptz[] NOT NULL CHECK (cardinality(failed_at) BETWEEN 1 AND 5),
  expires_at timestamptz NOT NULL
);

CREATE INDEX login_attempts_expires_at_idx ON app.login_attempts (expires_at);
