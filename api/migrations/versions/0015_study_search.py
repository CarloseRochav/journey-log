"""study search"""

from pathlib import Path

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# Full-text search over the generated search column of 0014 (spec 07, slice 05)
FILES = [
    "functions/study_search.sql",
]


def upgrade() -> None:
    bind = op.get_bind()
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for file in FILES:
        statements = (SQL / file).read_text(encoding="utf-8")
        bind.exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
