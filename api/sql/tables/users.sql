-- Outside tenant RLS: login finds a user before any tenant is known
CREATE TABLE app.users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL UNIQUE CHECK (email <> '' AND email = lower(email)),
  password_hash text NOT NULL CHECK (password_hash <> ''),
  timezone text NOT NULL,  -- IANA name, checked by app.user_create
  created_at timestamptz NOT NULL DEFAULT now()
);
