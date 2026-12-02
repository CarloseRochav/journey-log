import os
import subprocess
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import DictRow

from metrics import query

API_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE = "journey_test"


def require_test_database(url: str) -> str:
    """Return the URL, or raise unless it names exactly the test database."""
    name = conninfo_to_dict(url).get("dbname")
    if name != TEST_DATABASE:
        raise RuntimeError(f"Tests only run against {TEST_DATABASE}, not {name!r}")
    return url


def run_bootstrap(superuser_url: str) -> None:
    """Run the bootstrap script over TCP, as the superuser."""
    parts = conninfo_to_dict(superuser_url)
    env = {
        **os.environ,
        "PGHOST": str(parts["host"]),
        "PGPORT": str(parts.get("port", 5432)),
        "PGUSER": str(parts["user"]),
        "PGPASSWORD": str(parts["password"]),
    }
    script = API_DIR / "bootstrap" / "00_roles.sh"
    result = subprocess.run(["bash", script], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def rebuild_database(superuser_url: str) -> None:
    """Drop journey_test and create it empty. Leftovers could hide a failure."""
    with psycopg.connect(superuser_url, autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(TEST_DATABASE))
        )
    run_bootstrap(superuser_url)


def upgrade(owner_url: str, revision: str) -> None:
    config = Config(API_DIR / "alembic.ini")
    config.attributes["database_url"] = require_test_database(owner_url)
    command.upgrade(config, revision)


def upgrade_to_head(owner_url: str) -> None:
    upgrade(owner_url, "head")


def function_definitions(owner_url: str) -> list[DictRow]:
    """Every function of schema app with its grants, to compare two databases."""
    with psycopg.connect(owner_url) as conn:
        return query(
            conn,
            b"""
            SELECT p.oid::regprocedure::text AS name, pg_get_functiondef(p.oid) AS definition,
              p.proacl::text AS grants
            FROM pg_proc p
            WHERE p.pronamespace = 'app'::regnamespace
            ORDER BY name
            """,
        )
