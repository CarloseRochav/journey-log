-- The tenant of this transaction, or null. Runs as the caller and without SET, so it can
-- be inlined into policies. No grant: policies and functions run as the owner.
CREATE OR REPLACE FUNCTION app.current_user_id()
RETURNS uuid
LANGUAGE sql STABLE
AS $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;
