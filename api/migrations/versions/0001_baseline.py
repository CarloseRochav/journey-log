"""baseline"""

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA app")
    op.execute("REVOKE ALL ON SCHEMA app FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA app TO journey_api")
    # Must be global: a per-schema REVOKE cannot undo the built-in PUBLIC grant
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE journey_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC"
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
