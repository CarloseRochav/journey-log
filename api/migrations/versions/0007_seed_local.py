"""seed local"""

from pathlib import Path

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

FILES = [
    "functions/metric_upsert.sql",
    "functions/tracker_upsert.sql",
    "functions/user_set_timezone.sql",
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
