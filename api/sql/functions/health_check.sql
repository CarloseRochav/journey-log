-- True when a migration has been applied
CREATE OR REPLACE FUNCTION app.health_check()
RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$ SELECT EXISTS (SELECT 1 FROM public.alembic_version) $$;

GRANT EXECUTE ON FUNCTION app.health_check() TO journey_api;
