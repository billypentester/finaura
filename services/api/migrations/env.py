"""Alembic environment.

The database URL comes from ``FINURA_DATABASE_URL`` unless a caller (such as the
test suite) sets ``sqlalchemy.url`` on the Alembic config explicitly.
"""

from alembic import context
from sqlalchemy import create_engine, pool

from finura.core.config import get_settings
from finura.db.all_models import Base

config = context.config
target_metadata = Base.metadata


def _database_url() -> str:
    explicit = config.get_main_option("sqlalchemy.url")
    return explicit or get_settings().validated_database_url()


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
