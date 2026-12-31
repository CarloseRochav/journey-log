"""time since the last lapse in abstinence_status (spec 11)"""

from pathlib import Path

from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

FILES = ["functions/abstinence_status.sql"]


def upgrade() -> None:
    for file in FILES:
        # As is: no bind parameters, so % and : in SQL files need no escaping
        statements = (SQL / file).read_text(encoding="utf-8")
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
