-- Newest first, without bodies and values. Null is no filter and no limit. The cursor is the
-- last entry_date of the page before.
-- Migration 0005 applies this file before 0021 adds entry_time: PL/pgSQL, whose body is not
-- checked until it runs.
DROP FUNCTION IF EXISTS app.entries_list(date, date, text, date, integer);

CREATE FUNCTION app.entries_list(
  p_from date, p_to date, p_tag text, p_cursor date, p_limit integer
)
RETURNS TABLE (
  id uuid, entry_date date, entry_time time, title text, tags text[],
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
  SELECT
    e.id, e.entry_date, e.entry_time, e.title,
    ARRAY(
      SELECT t.name
      FROM app.entry_tags et
      JOIN app.tags t ON t.user_id = et.user_id AND t.id = et.tag_id
      WHERE et.user_id = e.user_id AND et.entry_id = e.id
      ORDER BY t.name
    ),
    e.created_at, e.updated_at
  FROM app.entries e
  -- Bounds, not IS NULL OR: those could not use the index on (user_id, entry_date)
  WHERE e.entry_date >= coalesce(p_from, '-infinity')
    AND e.entry_date <= coalesce(p_to, 'infinity')
    AND e.entry_date < coalesce(p_cursor, 'infinity')
    AND (
      p_tag IS NULL
      OR EXISTS (
        SELECT FROM app.entry_tags et
        JOIN app.tags t ON t.user_id = et.user_id AND t.id = et.tag_id
        WHERE et.user_id = e.user_id
          AND et.entry_id = e.id
          -- As app.entry_tags_set writes it
          AND t.name = lower(regexp_replace(p_tag, '^\s+|\s+$', '', 'g'))
      )
    )
  ORDER BY e.entry_date DESC
  LIMIT p_limit;
END
$$;

GRANT EXECUTE ON FUNCTION app.entries_list(date, date, text, date, integer) TO journey_api;
