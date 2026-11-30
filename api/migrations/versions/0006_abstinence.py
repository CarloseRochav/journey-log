"""abstinence"""

from pathlib import Path

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# In order: SQL functions are checked against the tables and functions they use
FILES = [
    "tables/abstinence_trackers.sql",
    "tables/abstinence_lapses.sql",
    "functions/lapse_check.sql",
    "functions/trackers_list.sql",
    "functions/tracker_create.sql",
    "functions/tracker_update.sql",
    "functions/lapse_create.sql",
    "functions/lapse_update.sql",
    "functions/lapse_void.sql",
    "functions/lapse_unvoid.sql",
    "functions/lapse_undo.sql",
    "functions/lapses_list.sql",
    "functions/abstinence_status.sql",
]


def upgrade() -> None:
    for file in FILES:
        # As is: no bind parameters, so % and : in SQL files need no escaping
        op.get_bind().exec_driver_sql(
            (SQL / file).read_text(encoding="utf-8"),
            execution_options={"no_parameters": True},
        )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
