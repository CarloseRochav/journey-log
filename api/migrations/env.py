import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, make_url
from sqlalchemy.pool import NullPool

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

if context.is_offline_mode():
    raise RuntimeError("Offline mode is not supported")

# Tests pass their URL as an attribute; everything else uses the environment
database_url: str = (
    config.attributes.get("database_url") or os.environ["JOURNEY_MIGRATION_DATABASE_URL"]
)
engine = create_engine(
    make_url(database_url).set(drivername="postgresql+psycopg"), poolclass=NullPool
)

with engine.connect() as connection:
    # public, so schema app holds only application objects
    context.configure(connection=connection, version_table_schema="public")
    with context.begin_transaction():
        context.run_migrations()
