-- unaccent as IMMUTABLE, for the generated search column of app.study_notes and the queries
-- against it (spec 07). Names the function and the dictionary with their schema, so the result
-- never depends on search_path: the index and a query always agree. The extension is the
-- bootstrap's (api/bootstrap/00_roles.sh). Called by the owner's functions only: no grant.
CREATE OR REPLACE FUNCTION app.study_unaccent(text)
RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
AS $$
  SELECT public.unaccent('public.unaccent'::regdictionary, $1)
$$;
