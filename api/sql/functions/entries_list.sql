-- Newest first, without bodies and values. Null is no filter and no limit. The cursor is the
-- last entry_date of the page before.
CREATE OR REPLACE FUNCTION app.entries_list(
  p_from date, p_to date, p_tag text, p_cursor date, p_limit integer
)
RETURNS TABLE (
  id uuid, entry_date date, title text, tags text[],
  created_at timestamptz, updated_at timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = app, pg_temp
AS $$
  SELECT
    e.id, e.entry_date, e.title,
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
  LIMIT p_limit
$$;

GRANT EXECUTE ON FUNCTION app.entries_list(date, date, text, date, integer) TO journey_api;
