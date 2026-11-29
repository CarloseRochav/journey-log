"""${message}"""

from alembic import op

revision: str = ${repr(up_revision).replace("'", '"')}
down_revision: str | None = ${repr(down_revision).replace("'", '"')}
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.execute("")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
