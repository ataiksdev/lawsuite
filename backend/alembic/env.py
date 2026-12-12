from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.core.config import settings
from app.core.database import Base

# Import all models so Alembic autogenerate detects them
import app.models  # noqa: F401 — registers all models on Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# sync_database_url pins the psycopg2 driver: a bare postgresql:// URL would
# otherwise get SQLAlchemy 2.1's default driver (psycopg 3), which is not installed.
config.set_main_option("sqlalchemy.url", settings.sync_database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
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
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()

        # Re-apply row-level security after every migration run, so a new tenant
        # table is protected on the next start without a manual step. It is
        # safe to repeat, and a failure stops the start rather than letting
        # the API run with a table unprotected.
        from app.models.rls import apply_rls

        if apply_rls(connection):
            print("RLS policies applied.")
        else:
            print("RLS policies skipped: not every tenant table exists at this revision.")


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
