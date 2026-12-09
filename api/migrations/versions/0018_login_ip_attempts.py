"""login attempts per client address"""

from pathlib import Path

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# A new function, not a new signature of app.login_attempt_start: the API that runs while
# this migration is deployed still logs in
FILES = [
    "tables/login_ip_attempts.sql",
    "functions/login_ip_attempt_start.sql",
]


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for file in FILES:
        statements = (SQL / file).read_text(encoding="utf-8")
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
