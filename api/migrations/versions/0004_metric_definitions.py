"""metric definitions"""

from pathlib import Path

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# In order: SQL functions are checked against the tables and functions they use
FILES = [
    "tables/metric_definitions.sql",
    "functions/metrics_seed.sql",
    "functions/metric_define.sql",
    "functions/metric_update.sql",
    "functions/metric_archive.sql",
    "functions/metrics_list.sql",
    "functions/user_create.sql",  # again, for databases that have 0003
]

# The tenant is set for each user: FORCE RLS binds the owner too
BACKFILL = """
DO $$
DECLARE
  v_id uuid;
BEGIN
  FOR v_id IN SELECT id FROM app.users LOOP
    PERFORM set_config('app.user_id', v_id::text, true);
    PERFORM app.metrics_seed();
  END LOOP;
  PERFORM set_config('app.user_id', '', true);
END
$$
"""


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for statements in [*((SQL / file).read_text(encoding="utf-8") for file in FILES), BACKFILL]:
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
