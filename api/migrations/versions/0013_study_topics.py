"""study topics"""

from pathlib import Path

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# In order: the table, the depth constant before the functions that use it, then the export,
# which gains study_topics (spec 07, slice 01)
FILES = [
    "tables/study_topics.sql",
    "functions/study_max_depth.sql",
    "functions/study_topic_create.sql",
    "functions/study_topic_update.sql",
    "functions/study_topic_move.sql",
    "functions/study_topic_archive.sql",
    "functions/study_topic_restore.sql",
    "functions/study_topics_tree.sql",
    "functions/export_user_data.sql",
]


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for file in FILES:
        statements = (SQL / file).read_text(encoding="utf-8")
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
