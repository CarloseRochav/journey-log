"""study log and stats"""

from pathlib import Path

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# The log, the weekly totals and the streak read live notes by date, never by topic: the listing
# index starts with the topic, so they get their own
ALTERS = """
CREATE INDEX study_notes_day_idx
  ON app.study_notes (user_id, note_date)
  WHERE deleted_at IS NULL;
"""

# The study log and its stats (spec 07, slice 06)
FILES = [
    "functions/study_log.sql",
    "functions/study_week_totals.sql",
    "functions/study_streak.sql",
]


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for statements in [ALTERS, *((SQL / file).read_text(encoding="utf-8") for file in FILES)]:
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
