"""entries"""

from pathlib import Path

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# In order: SQL functions are checked against the tables and functions they use
FILES = [
    "tables/entries.sql",
    "tables/tags.sql",
    "tables/entry_tags.sql",
    "tables/entry_metrics.sql",
    "functions/entry_metrics_check.sql",
    "functions/entry_get.sql",
    "functions/entries_list.sql",
    "functions/tags_list.sql",
    "functions/entry_delete.sql",
    "functions/entry_tags_set.sql",
    "functions/entry_create.sql",
    "functions/entry_update.sql",
    "functions/entry_metrics_set.sql",
    "functions/entry_log.sql",
    "functions/metric_update.sql",  # again, for databases that have 0004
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
