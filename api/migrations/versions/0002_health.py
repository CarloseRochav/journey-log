"""health"""

from pathlib import Path

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: None = None
depends_on: None = None

FUNCTIONS = Path(__file__).resolve().parents[2] / "sql" / "functions"


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    op.get_bind().exec_driver_sql(
        (FUNCTIONS / "health_check.sql").read_text(encoding="utf-8"),
        execution_options={"no_parameters": True},
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
