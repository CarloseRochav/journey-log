"""entry time and same-day editing (spec 13)"""

from pathlib import Path

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# The time of day of an entry, in the user's time zone like entry_date; null is unknown
ALTERS = """
ALTER TABLE app.entries
  ADD COLUMN entry_time time(0);
"""

# In order: entry_metrics_set loses its grant to the API with the function it replaces
FILES = [
    "functions/entry_get.sql",
    "functions/entries_list.sql",
    "functions/entry_metrics_set.sql",
    "functions/entry_create.sql",
    "functions/entry_update.sql",
    "functions/entry_log.sql",
]

# Of an entry created on its own date, that moment. The tenant is set for each user: FORCE RLS
# binds the owner too
BACKFILL = """
DO $$
DECLARE
  v_user record;
BEGIN
  FOR v_user IN SELECT id, timezone FROM app.users LOOP
    PERFORM set_config('app.user_id', v_user.id::text, true);
    UPDATE app.entries e
    SET entry_time = date_trunc('minute', e.created_at AT TIME ZONE v_user.timezone)::time
    WHERE e.user_id = v_user.id
      AND (e.created_at AT TIME ZONE v_user.timezone)::date = e.entry_date;
  END LOOP;
  PERFORM set_config('app.user_id', '', true);
END
$$
"""


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    files = [(SQL / file).read_text(encoding="utf-8") for file in FILES]
    for statements in [ALTERS, *files, BACKFILL]:
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
