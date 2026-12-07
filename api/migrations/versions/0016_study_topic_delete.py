"""study topic delete"""

from pathlib import Path

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# Deleting an empty topic (spec 07, slice 08), and a note save that reports a topic deleted
# meanwhile as unknown_topic
FILES = [
    "functions/study_topic_delete.sql",
    "functions/study_note_save.sql",
]


def upgrade() -> None:
    bind = op.get_bind()
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for file in FILES:
        statements = (SQL / file).read_text(encoding="utf-8")
        bind.exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
