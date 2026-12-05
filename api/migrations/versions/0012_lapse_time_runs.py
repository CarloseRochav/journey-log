"""lapse time and abstinence runs"""

from pathlib import Path

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# The time of day of a lapse, in the user's time zone like lapse_on; null is unknown
ALTERS = """
ALTER TABLE app.abstinence_lapses
  ADD COLUMN lapse_time time(0);
"""

# In order: lapse_check before the functions that call it, the column before every file
FILES = [
    "functions/lapse_check.sql",
    "functions/lapse_create.sql",
    "functions/lapse_update.sql",
    "functions/lapse_void.sql",
    "functions/lapse_unvoid.sql",
    "functions/lapses_list.sql",
    "functions/abstinence_runs.sql",
]


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for statements in [ALTERS, *((SQL / file).read_text(encoding="utf-8") for file in FILES)]:
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
