"""study notes"""

from pathlib import Path

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

# The owner role cannot create the extension: the bootstrap does. Stop before any change, with
# a message that says what to run, rather than at the first use of public.unaccent
REQUIRE_UNACCENT = """
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'unaccent') THEN
    RAISE EXCEPTION 'the unaccent extension is missing: run api/bootstrap/00_roles.sh';
  END IF;
END
$$;
"""

# In order: the wrapper before the table whose generated column uses it, the path helper before
# the functions that call it, then the tree (real note counts) and the export, which gains
# study_notes (spec 07, slice 02)
FILES = [
    "functions/study_unaccent.sql",
    "tables/study_notes.sql",
    "functions/study_topic_path.sql",
    "functions/study_note_get.sql",
    "functions/study_note_save.sql",
    "functions/study_notes_list.sql",
    "functions/study_note_trash.sql",
    "functions/study_note_restore.sql",
    "functions/study_notes_trash_list.sql",
    "functions/study_topics_tree.sql",
    "functions/export_user_data.sql",
]


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(REQUIRE_UNACCENT, execution_options={"no_parameters": True})
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for file in FILES:
        statements = (SQL / file).read_text(encoding="utf-8")
        bind.exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
