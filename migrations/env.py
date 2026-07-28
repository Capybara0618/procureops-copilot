from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.models.base import Base
import app.models.entities  # noqa: F401


config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

database_url = os.getenv("DATABASE_URL")
if database_url:
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

target_metadata = Base.metadata
EXTERNAL_RUNTIME_TABLES = {
    "checkpoint_migrations",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
}


def include_object(object_, name: str | None, type_: str, reflected: bool, compare_to) -> bool:
    """Exclude PostgreSQL-only vector objects that are owned by explicit migrations.

    The ORM model intentionally stays portable for SQLite tests, while the
    initial PostgreSQL migration creates the pgvector column and HNSW index.
    Without this boundary Alembic autogenerate incorrectly proposes removing
    both objects on every PostgreSQL schema check.
    """
    if not reflected:
        return True
    if type_ == "table" and name in EXTERNAL_RUNTIME_TABLES:
        return False
    table_name = getattr(getattr(object_, "table", None), "name", "")
    if table_name in EXTERNAL_RUNTIME_TABLES:
        return False
    if type_ == "column" and table_name == "chunks" and name == "embedding_vector":
        return False
    if type_ == "index" and name == "idx_chunks_embedding_vector_hnsw":
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=include_object,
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
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
