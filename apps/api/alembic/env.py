import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context
from app.auth.models import Base
from app.auth.service import normalize_database_url

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
database_url = os.environ.get("DATABASE_URL")
if database_url:
    config.set_main_option("sqlalchemy.url", normalize_database_url(database_url))
target_metadata = Base.metadata
isolated_schema = os.environ.get("ALEMBIC_SCHEMA")
if isolated_schema and not isolated_schema.startswith("feature006_test_"):
    raise RuntimeError("ALEMBIC_SCHEMA must be a verified Feature 006 test schema")


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        if isolated_schema:
            connection.exec_driver_sql(f'SET search_path TO "{isolated_schema}"')
            connection.commit()
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_offline() if context.is_offline_mode() else run_migrations_online()
