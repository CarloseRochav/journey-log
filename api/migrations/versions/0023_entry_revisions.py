"""history of the changes to an entry (spec 13)"""

from pathlib import Path

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

FILES = [
    "tables/entry_revisions.sql",
    "functions/entry_revision_add.sql",
    "functions/entry_revisions_list.sql",
    "functions/entry_metrics_set.sql",
    "functions/entry_update.sql",
    "functions/entry_log.sql",
    "functions/export_user_data.sql",
]


def upgrade() -> None:
    for file in FILES:
        # As is: no bind parameters, so % and : in SQL files need no escaping
        statements = (SQL / file).read_text(encoding="utf-8")
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
