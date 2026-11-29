"""broken"""

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.execute("SELECT app.no_such_function()")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
