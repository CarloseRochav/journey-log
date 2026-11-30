-- Trigger: a value must fit its metric. JL422 unknown_metric, metric_archived, invalid_value.
-- No grant. NaN and infinity are left to the CHECK of the table.
CREATE OR REPLACE FUNCTION app.entry_metrics_check()
RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
DECLARE
  v_metric record;
BEGIN
  -- Locked against app.metric_update and app.metric_archive until this transaction ends
  SELECT m.kind, m.min, m.max, m.archived INTO v_metric
  FROM app.metric_definitions m
  WHERE m.user_id = NEW.user_id AND m.id = NEW.metric_id
  FOR SHARE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'unknown_metric' USING ERRCODE = 'JL422';
  END IF;

  -- ON CONFLICT DO UPDATE fires this as an insert first, also for a stored value
  IF v_metric.archived AND NOT EXISTS (
    SELECT FROM app.entry_metrics em
    WHERE em.user_id = NEW.user_id
      AND em.entry_id = NEW.entry_id
      AND em.metric_id = NEW.metric_id
  ) THEN
    RAISE EXCEPTION 'metric_archived' USING ERRCODE = 'JL422';
  END IF;

  -- A null min or max is no limit
  IF NEW.value < v_metric.min
    OR NEW.value > v_metric.max
    OR (v_metric.kind IN ('integer', 'scale', 'duration') AND NEW.value <> trunc(NEW.value))
    OR (v_metric.kind = 'boolean' AND NEW.value NOT IN (0, 1))
    OR (v_metric.kind = 'duration' AND NEW.value < 0)
  THEN
    RAISE EXCEPTION 'invalid_value' USING ERRCODE = 'JL422';
  END IF;

  RETURN NEW;
END
$$;

CREATE OR REPLACE TRIGGER entry_metrics_check
BEFORE INSERT OR UPDATE ON app.entry_metrics
FOR EACH ROW EXECUTE FUNCTION app.entry_metrics_check();
