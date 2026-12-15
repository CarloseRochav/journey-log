"""client ids on every create (spec 09)"""

from pathlib import Path

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

FILES = [
    "functions/client_id.sql",
    "functions/metric_define.sql",
    "functions/kpi_create.sql",
    "functions/entry_create.sql",
    "functions/tracker_create.sql",
    "functions/lapse_create.sql",
    "functions/study_topic_create.sql",
    "functions/study_note_save.sql",
]


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for file in FILES:
        statements = (SQL / file).read_text(encoding="utf-8")
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
