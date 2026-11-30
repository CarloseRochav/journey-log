"""kpis, dashboard flags and tracker craving link"""

from pathlib import Path

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: None = None
depends_on: None = None

SQL = Path(__file__).resolve().parents[2] / "sql"

ALTERS = """
ALTER TABLE app.metric_definitions
  ADD COLUMN show_on_dashboard boolean NOT NULL DEFAULT true;

ALTER TABLE app.abstinence_trackers
  ADD COLUMN craving_metric_id uuid;

ALTER TABLE app.abstinence_trackers
  ADD CONSTRAINT abstinence_trackers_craving_metric_fkey
  FOREIGN KEY (user_id, craving_metric_id)
  REFERENCES app.metric_definitions (user_id, id);

CREATE INDEX abstinence_trackers_user_craving_metric_idx
  ON app.abstinence_trackers (user_id, craving_metric_id)
  WHERE craving_metric_id IS NOT NULL;
"""

# In order: tables exist before SQL functions are checked against them
FILES = [
    "tables/kpis.sql",
    "functions/metric_define.sql",
    "functions/metric_update.sql",
    "functions/metric_archive.sql",
    "functions/metrics_list.sql",
    "functions/metric_upsert.sql",
    "functions/tracker_create.sql",
    "functions/tracker_update.sql",
    "functions/trackers_list.sql",
    "functions/tracker_upsert.sql",
    "functions/kpi_create.sql",
    "functions/kpi_update.sql",
    "functions/kpi_delete.sql",
    "functions/kpis_list.sql",
]


def upgrade() -> None:
    # As is: no bind parameters, so % and : in SQL files need no escaping
    for statements in [ALTERS, *((SQL / file).read_text(encoding="utf-8") for file in FILES)]:
        op.get_bind().exec_driver_sql(statements, execution_options={"no_parameters": True})


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only")
