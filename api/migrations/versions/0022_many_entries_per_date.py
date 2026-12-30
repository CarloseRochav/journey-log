"""several entries per date (spec 13)"""

from pathlib import Path

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# is_day_log marks the entry that quick log writes to, one per date at most. Until now that was
# the only entry of the date: the first default gives every stored row true. An UPDATE would
# need the tenant of each, as FORCE RLS binds the owner too.
ALTERS = """
ALTER TABLE app.entries
  ADD COLUMN is_day_log boolean NOT NULL DEFAULT true,
  DROP CONSTRAINT entries_user_id_entry_date_key;
ALTER TABLE app.entries
  ALTER COLUMN is_day_log SET DEFAULT false;
CREATE UNIQUE INDEX entries_day_log_key ON app.entries (user_id, entry_date) WHERE is_day_log;
-- The order of app.entries_list
CREATE INDEX entries_list_idx
  ON app.entries (user_id, entry_date, coalesce(entry_time, '00:00'), id);
"""

FILES = [
    "functions/entries_list.sql",
    "functions/entry_create.sql",
    "functions/entry_log.sql",
    "functions/entry_log_get.sql",
    "functions/metric_streak.sql",
    "functions/metric_summary.sql",
    "functions/export_user_data.sql",
]


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    files = [(SQL / file).read_text(encoding="utf-8") for file in FILES]
    for statements in [ALTERS, *files]:
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
