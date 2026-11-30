"""throwaway: weak policy"""

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.execute("ALTER POLICY tenant_isolation ON app.entries USING (true)")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
