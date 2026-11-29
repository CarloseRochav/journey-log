"""auth"""

from pathlib import Path

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# In order: SQL functions are checked against the tables and functions they use
FILES = [
    "tables/users.sql",
    "tables/sessions.sql",
    "functions/current_user_id.sql",
    "functions/user_create.sql",
    "functions/user_get_by_email.sql",
    "functions/user_set_password.sql",
    "functions/session_create.sql",
    "functions/session_get.sql",
    "functions/session_delete.sql",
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
