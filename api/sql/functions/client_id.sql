-- The id of a record a create makes (spec 09): the payload's field, made by the client so a
-- retry finds the row of its first attempt, or a new one when the field is absent or null.
-- JL422 invalid_id: not a UUID, or the nil UUID. The API refuses both first. Called by the
-- create functions, as the owner: no grant.
CREATE OR REPLACE FUNCTION app.client_id(p_payload jsonb, p_field text DEFAULT 'id')
RETURNS uuid
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_raw text := p_payload->>p_field;
BEGIN
  IF v_raw IS NULL THEN
    RETURN gen_random_uuid();
  END IF;
  IF NOT pg_input_is_valid(v_raw, 'uuid')
    OR v_raw::uuid = '00000000-0000-0000-0000-000000000000'::uuid THEN
    RAISE EXCEPTION 'invalid_id' USING ERRCODE = 'JL422';
  END IF;
  RETURN v_raw::uuid;
END
$$;
